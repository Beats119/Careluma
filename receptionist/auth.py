"""Authentication: password hashing + JWT, no hand-rolled crypto.

- Passwords: ``bcrypt`` (``gensalt``/``hashpw``/``checkpw``) directly.
  ``passlib`` was evaluated and rejected: its bcrypt backend reads
  ``bcrypt.__about__``, removed in bcrypt >= 4.1, so every hash logs
  an ``AttributeError`` (see ``docs/decisions.md`` DV-2).
- Tokens: ``python-jose`` JWT, HS256. Short-lived access tokens
  (15 min) + longer refresh tokens (7 days). The secret comes from
  the ``JWT_SECRET`` environment variable; when it is unset the app
  generates an ephemeral random secret at startup and logs a warning
  — tokens then stop working on restart, which is safe but means
  production *must* set ``JWT_SECRET``.
- Users live in the ``users`` table (see :mod:`receptionist.models`).
  The lookup by email goes through the ``SECURITY DEFINER``
  function ``auth_get_user_by_email`` on Postgres (login must find a
  user before its clinic is known, so RLS cannot do the lookup); on
  the SQLite fallback it is a plain case-insensitive query.
- There is no self-registration endpoint in Step 1: accounts are
  created by an operator via ``python -m receptionist.cli
  create-user``. That is deliberate — a clinic SaaS must not let
  strangers create tenant accounts.
"""

from __future__ import annotations

import logging
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import bcrypt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError, jwt
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from .models import Role, User

logger = logging.getLogger(__name__)

ALGORITHM = "HS256"
ACCESS_TOKEN_MINUTES = 15
REFRESH_TOKEN_DAYS = 7
MAX_PASSWORD_BYTES = 72  # bcrypt silently truncates beyond 72 bytes

_bearer = HTTPBearer(auto_error=False)


class InvalidTokenError(ValueError):
    """Expired, malformed or forged token."""


class InvalidCredentialsError(ValueError):
    """Wrong email/password (generic on purpose — login must not
    reveal whether the email exists)."""


def hash_password(password: str) -> str:
    """bcrypt hash. Raises ValueError on empty or over-long input."""
    if not password:
        raise ValueError("password must not be empty.")
    if len(password.encode("utf-8")) > MAX_PASSWORD_BYTES:
        raise ValueError("password must be at most 72 bytes (bcrypt limit).")
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode()


def verify_password(password: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode("utf-8"), hashed.encode())
    except (ValueError, TypeError):
        return False


def get_jwt_secret(env_secret: str | None) -> tuple[str, bool]:
    """Return (secret, is_ephemeral). An ephemeral secret is safe
    (random per process) but invalidates tokens on restart."""
    if env_secret:
        return env_secret, False
    secret = secrets.token_urlsafe(48)
    logger.warning(
        "jwt_secret_ephemeral: JWT_SECRET is not set — generated a "
        "random secret for this process only. Set JWT_SECRET in "
        "production so logins survive restarts.")
    return secret, True


def create_token(subject: dict, secret: str,
                 expires: timedelta, token_type: str) -> str:
    now = datetime.now(UTC)
    payload = {
        **subject,
        "type": token_type,
        "iat": now,
        "exp": now + expires,
    }
    return jwt.encode(payload, secret, algorithm=ALGORITHM)


def create_access_token(user: User, secret: str) -> str:
    return create_token(
        {"sub": str(user.id), "email": user.email, "role": user.role,
         "clinic_id": user.clinic_id},
        secret, timedelta(minutes=ACCESS_TOKEN_MINUTES), "access")


def create_refresh_token(user: User, secret: str) -> str:
    return create_token(
        {"sub": str(user.id), "email": user.email, "role": user.role,
         "clinic_id": user.clinic_id},
        secret, timedelta(days=REFRESH_TOKEN_DAYS), "refresh")


def decode_token(token: str, secret: str, expected_type: str) -> dict:
    try:
        payload = jwt.decode(token, secret, algorithms=[ALGORITHM])
    except JWTError as exc:
        raise InvalidTokenError(f"invalid token: {exc}") from exc
    if payload.get("type") != expected_type:
        raise InvalidTokenError(
            f"wrong token type: expected {expected_type!r}.")
    return payload


@dataclass
class TokenUser:
    """What a validated access token proves: who, which role, which
    clinic. Every API query is scoped by ``clinic_id``."""

    id: int
    email: str
    role: str
    clinic_id: int

    @property
    def role_enum(self) -> Role:
        return Role(self.role)

    def is_owner(self) -> bool:
        return self.role == Role.OWNER.value


class AuthStore:
    """User accounts on a SQLAlchemy engine (Postgres in production,
    SQLite in the zero-account fallback). Only the users table is
    touched here; appointments live in the store modules."""

    def __init__(self, engine, session_factory=None):
        from sqlalchemy.orm import sessionmaker

        self.engine = engine
        self._sessions = session_factory or sessionmaker(
            bind=engine, expire_on_commit=False)

    @property
    def is_postgres(self) -> bool:
        return self.engine.dialect.name == "postgresql"

    def ensure_schema(self) -> None:
        from .models import Base

        Base.metadata.create_all(self.engine, tables=[User.__table__])

    @staticmethod
    def _scope(session: Session, clinic_id: int) -> None:
        """Set the RLS tenancy token for this transaction. On SQLite
        this is a no-op (no RLS there); on Postgres it must run
        before any scoped read, or the row is invisible."""
        session.execute(
            text("SELECT set_config('app.current_clinic_id', :cid, true)"),
            {"cid": str(clinic_id)},
        )

    def create_user(self, email: str, password: str, role: str,
                    clinic_id: int) -> User:
        email = email.strip().lower()
        if "@" not in email or not email:
            raise ValueError(f"invalid email {email!r}.")
        if role not in {r.value for r in Role}:
            raise ValueError(
                f"invalid role {role!r}; use one of "
                f"{', '.join(r.value for r in Role)}.")
        hashed = hash_password(password)
        with self._sessions() as session, session.begin():
            if self.is_postgres:
                self._scope(session, clinic_id)
            existing = session.execute(
                select(User).where(User.email == email)
            ).scalar_one_or_none()
            if existing is not None:
                raise ValueError(
                    f"a user with email {email!r} already exists.")
            user = User(email=email, hashed_password=hashed, role=role,
                        clinic_id=clinic_id)
            session.add(user)
            session.flush()
            session.refresh(user)
            logger.info("user_created email=%s role=%s clinic_id=%s",
                        email, role, clinic_id)
            return user

    def get_by_email(self, email: str) -> User | None:
        email = email.strip().lower()
        with self._sessions() as session:
            if self.is_postgres:
                row = session.execute(
                    text("SELECT id, clinic_id, email, hashed_password, "
                         "role, is_active, created_at "
                         "FROM auth_get_user_by_email(:email)"),
                    {"email": email},
                ).fetchone()
                if row is None:
                    return None
                return User(id=row[0], clinic_id=row[1], email=row[2],
                            hashed_password=row[3], role=row[4],
                            is_active=row[5], created_at=row[6])
            return session.execute(
                select(User).where(User.email == email)).scalar_one_or_none()

    def get_by_id(self, user_id: int, clinic_id: int | None = None) -> User | None:
        """``clinic_id`` comes from the validated token: without it
        RLS hides the row from the restricted app role."""
        with self._sessions() as session:
            if self.is_postgres and clinic_id is not None:
                with session.begin():
                    self._scope(session, clinic_id)
                    return session.get(User, user_id)
            return session.get(User, user_id)

    def authenticate(self, email: str, password: str) -> User:
        """Return the user on success; raise InvalidCredentialsError
        otherwise (same error for unknown email and wrong password)."""
        user = self.get_by_email(email)
        if user is None or not user.is_active:
            raise InvalidCredentialsError("invalid email or password.")
        if not verify_password(password, user.hashed_password):
            raise InvalidCredentialsError("invalid email or password.")
        return user

    def list_users(self, clinic_id: int) -> list[User]:
        with self._sessions() as session:
            if self.is_postgres:
                with session.begin():
                    self._scope(session, clinic_id)
                    return list(session.execute(
                        select(User).where(User.clinic_id == clinic_id)
                        .order_by(User.email)).scalars().all())
            return list(session.execute(
                select(User).where(User.clinic_id == clinic_id)
                .order_by(User.email)).scalars().all())

    def set_active(self, user_id: int, active: bool) -> User | None:
        with self._sessions() as session:
            user = session.get(User, user_id)
            if user is None:
                return None
            user.is_active = active
            session.commit()
            session.refresh(user)
            return user


# -- FastAPI dependencies ----------------------------------------------
# The app stores its AuthStore + JWT secret on app.state; the
# dependencies below read them from the request, so create_app() is
# the only place that wires auth up.

def _auth_store(request: Request) -> AuthStore:
    return request.app.state.auth_store


def _jwt_secret(request: Request) -> str:
    return request.app.state.jwt_secret


def get_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),  # noqa: B008 - FastAPI Depends() in defaults is the documented idiom
) -> TokenUser:
    """Require a valid access token. 401 when missing/invalid, and
    the token's user must still exist and be active."""
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated: send a Bearer access token.",
            headers={"WWW-Authenticate": "Bearer"})
    try:
        payload = decode_token(credentials.credentials, _jwt_secret(request),
                               "access")
    except InvalidTokenError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(exc),
            headers={"WWW-Authenticate": "Bearer"}) from exc
    user = _auth_store(request).get_by_id(
        int(payload["sub"]), clinic_id=int(payload["clinic_id"]))
    if user is None or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated: account not found or deactivated.",
            headers={"WWW-Authenticate": "Bearer"})
    return TokenUser(id=user.id, email=user.email, role=user.role,
                     clinic_id=user.clinic_id)


def require_roles(*roles: str):
    """Dependency factory: only users whose role is in ``roles`` may
    call the endpoint (403 otherwise). Use after get_current_user."""

    def _check(current: TokenUser = Depends(get_current_user)) -> TokenUser:  # noqa: B008 - FastAPI Depends() in defaults is the documented idiom
        if current.role not in roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"role {current.role!r} may not perform this action.")
        return current

    return _check
