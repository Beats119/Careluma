"""Auth: password hashing, JWT login/refresh, role checks, scoping.

Runs on the SQLite fallback (no Postgres needed) unless a test says
otherwise — the auth code is backend-agnostic by design.
"""

from __future__ import annotations

from datetime import timedelta

import pytest

from receptionist.auth import (
    AuthStore,
    InvalidCredentialsError,
    InvalidTokenError,
    create_access_token,
    create_refresh_token,
    create_token,
    decode_token,
    get_jwt_secret,
    hash_password,
    verify_password,
)
from receptionist.config import Settings
from receptionist.log import mask_phone
from tests.conftest import authed_client


@pytest.fixture
def auth_store(tmp_path):
    from sqlalchemy import create_engine

    engine = create_engine(f"sqlite:///{tmp_path / 'auth.db'}")
    store = AuthStore(engine)
    store.ensure_schema()
    return store


def test_hash_and_verify_roundtrip():
    hashed = hash_password("correct horse battery staple")
    assert hashed != "correct horse battery staple"
    assert hashed.startswith("$2b$")
    assert verify_password("correct horse battery staple", hashed) is True
    assert verify_password("wrong", hashed) is False
    assert verify_password("correct horse battery staple", "not-a-hash") is False


def test_hash_rejects_empty_and_overlong_passwords():
    with pytest.raises(ValueError):
        hash_password("")
    with pytest.raises(ValueError):
        hash_password("x" * 73)


def test_create_user_and_authenticate(auth_store):
    user = auth_store.create_user("Owner@Test.clinic", "Secret123!",
                                  "owner", 1)
    assert user.email == "owner@test.clinic"  # lowercased on write
    assert user.role == "owner"
    assert user.hashed_password != "Secret123!"
    assert auth_store.authenticate("owner@test.clinic", "Secret123!").id == user.id
    assert auth_store.authenticate("OWNER@test.clinic", "Secret123!").id == user.id


def test_authenticate_rejects_wrong_password_and_unknown_email(auth_store):
    auth_store.create_user("a@test.clinic", "Secret123!", "owner", 1)
    with pytest.raises(InvalidCredentialsError):
        auth_store.authenticate("a@test.clinic", "nope")
    with pytest.raises(InvalidCredentialsError):
        auth_store.authenticate("nobody@test.clinic", "Secret123!")


def test_duplicate_email_and_bad_role_rejected(auth_store):
    auth_store.create_user("dup@test.clinic", "Secret123!", "owner", 1)
    with pytest.raises(ValueError, match="already exists"):
        auth_store.create_user("dup@test.clinic", "Secret123!", "owner", 1)
    with pytest.raises(ValueError, match="invalid role"):
        auth_store.create_user("new@test.clinic", "Secret123!", "superuser", 1)
    with pytest.raises(ValueError, match="invalid email"):
        auth_store.create_user("not-an-email", "Secret123!", "owner", 1)


def test_deactivated_user_cannot_authenticate(auth_store):
    user = auth_store.create_user("off@test.clinic", "Secret123!",
                                  "receptionist", 1)
    auth_store.set_active(user.id, False)
    with pytest.raises(InvalidCredentialsError):
        auth_store.authenticate("off@test.clinic", "Secret123!")


def test_list_users_is_scoped_to_one_clinic(auth_store):
    auth_store.create_user("a@test.clinic", "Secret123!", "owner", 1)
    auth_store.create_user("b@test.clinic", "Secret123!", "doctor", 2)
    assert [u.email for u in auth_store.list_users(1)] == ["a@test.clinic"]
    assert [u.email for u in auth_store.list_users(2)] == ["b@test.clinic"]


def test_tokens_roundtrip_and_type_is_enforced(auth_store):
    user = auth_store.create_user("tok@test.clinic", "Secret123!",
                                  "doctor", 1)
    secret, _ = get_jwt_secret("test-secret")
    access = create_access_token(user, secret)
    refresh = create_refresh_token(user, secret)
    payload = decode_token(access, secret, "access")
    assert payload["email"] == "tok@test.clinic"
    assert payload["role"] == "doctor"
    assert payload["clinic_id"] == 1
    # A refresh token must not work as an access token, or vice versa.
    with pytest.raises(InvalidTokenError, match="wrong token type"):
        decode_token(refresh, secret, "access")
    with pytest.raises(InvalidTokenError, match="wrong token type"):
        decode_token(access, secret, "refresh")


def test_expired_and_forged_tokens_rejected(auth_store):
    user = auth_store.create_user("exp@test.clinic", "Secret123!",
                                  "owner", 1)
    secret, _ = get_jwt_secret("test-secret")
    expired = create_token({"sub": str(user.id)}, secret,
                           timedelta(seconds=-1), "access")
    with pytest.raises(InvalidTokenError):
        decode_token(expired, secret, "access")
    good = create_access_token(user, secret)
    with pytest.raises(InvalidTokenError):
        decode_token(good, "a-different-secret", "access")
    with pytest.raises(InvalidTokenError):
        decode_token("not.a.token", secret, "access")


def test_ephemeral_secret_when_jwt_secret_unset():
    secret, ephemeral = get_jwt_secret(None)
    assert ephemeral is True
    assert len(secret) > 20
    _, ephemeral2 = get_jwt_secret("set")
    assert ephemeral2 is False


# -- HTTP layer ------------------------------------------------------------

def test_login_success_returns_tokens(tmp_path):
    settings = Settings()
    settings.database.path = str(tmp_path / "api.db")
    client, _, _app = authed_client(settings, email="login@test.clinic")
    response = client.post("/auth/login", json={
        "email": "login@test.clinic", "password": "TestPass123!"})
    assert response.status_code == 200
    body = response.json()
    assert body["token_type"] == "bearer"
    assert body["access_token"] and body["refresh_token"]
    assert body["role"] == "owner"
    me = client.get("/auth/me",
                    headers={"Authorization": f"Bearer {body['access_token']}"})
    assert me.status_code == 200
    assert me.json()["email"] == "login@test.clinic"


def test_login_wrong_password_is_401_with_generic_message(tmp_path):
    settings = Settings()
    settings.database.path = str(tmp_path / "api.db")
    client, _, _ = authed_client(settings, email="login2@test.clinic")
    response = client.post("/auth/login", json={
        "email": "login2@test.clinic", "password": "WrongPass!"})
    assert response.status_code == 401
    assert response.json()["detail"] == "invalid email or password."


def test_api_without_token_is_401(tmp_path):
    settings = Settings()
    settings.database.path = str(tmp_path / "api.db")
    client, _headers, _ = authed_client(settings)
    client.headers.pop("Authorization", None)  # drop the default token
    assert client.get("/api/appointments").status_code == 401
    assert client.get("/").status_code == 401
    assert client.get("/api/calls").status_code == 401
    # Health stays public; voice webhooks stay public by design.
    assert client.get("/health").status_code == 200
    assert client.post("/voice", data={"CallSid": "CA1"}).status_code == 200


def test_api_with_forged_and_expired_tokens_is_401(tmp_path):
    settings = Settings()
    settings.database.path = str(tmp_path / "api.db")
    client, _headers, app = authed_client(settings)
    forged = create_token({"sub": "1", "email": "x@test.clinic",
                           "role": "owner", "clinic_id": 1},
                          "wrong-secret", timedelta(minutes=15), "access")
    assert client.get("/api/appointments",
                      headers={"Authorization": f"Bearer {forged}"}
                      ).status_code == 401
    user = app.state.auth_store.get_by_email("owner@test.clinic")
    expired = create_token({"sub": str(user.id)}, app.state.jwt_secret,
                           timedelta(seconds=-1), "access")
    assert client.get("/api/appointments",
                      headers={"Authorization": f"Bearer {expired}"}
                      ).status_code == 401


def test_refresh_flow_issues_a_new_access_token(tmp_path):
    settings = Settings()
    settings.database.path = str(tmp_path / "api.db")
    client, _, app = authed_client(settings, email="ref@test.clinic")
    user = app.state.auth_store.get_by_email("ref@test.clinic")
    refresh = create_refresh_token(user, app.state.jwt_secret)
    response = client.post("/auth/refresh", json={"refresh_token": refresh})
    assert response.status_code == 200
    assert response.json()["access_token"]
    # An access token is not a refresh token.
    access = create_access_token(user, app.state.jwt_secret)
    assert client.post("/auth/refresh",
                       json={"refresh_token": access}).status_code == 401
    # A forged refresh token is rejected.
    assert client.post("/auth/refresh",
                       json={"refresh_token": "junk"}).status_code == 401


def test_role_checks_on_owner_endpoints(tmp_path):
    settings = Settings()
    settings.database.path = str(tmp_path / "api.db")
    client, _, _ = authed_client(
        settings, role="receptionist", email="rec@test.clinic")
    assert client.get("/api/users").status_code == 403
    assert client.get("/api/audit").status_code == 403
    # The owner role can list users; the audit trail needs Postgres.
    owner_client, _, _ = authed_client(
        settings, role="owner", email="owner2@test.clinic")
    users = owner_client.get("/api/users")
    assert users.status_code == 200
    assert any(u["email"] == "rec@test.clinic" for u in users.json())
    assert owner_client.get("/api/audit").status_code == 404  # SQLite: no audit


def test_sqlite_mode_user_from_another_clinic_is_refused(tmp_path):
    settings = Settings()
    settings.database.path = str(tmp_path / "api.db")
    client, _, _ = authed_client(settings, clinic_id=2,
                                 email="other@test.clinic")
    response = client.get("/api/appointments")
    assert response.status_code == 403
    assert "single-clinic" in response.text


# -- phone masking -----------------------------------------------------------

def test_mask_phone_keeps_only_last_four_digits():
    assert mask_phone("9876543210") == "******3210"
    assert mask_phone("+91 98765 43210") == "********3210"
    assert mask_phone("") == "****"
    assert mask_phone("123") == "****"
    assert mask_phone(None) == "****"


def test_booking_log_masks_the_phone(tmp_path, caplog):
    import logging

    from receptionist.db import Store
    from tests.conftest import book, next_working_day

    store = Store(tmp_path / "mask.db")
    with caplog.at_level(logging.INFO, logger="receptionist.db"):
        book(store, "Dr. Ananya Rao", next_working_day())
    assert "9876543210" not in caplog.text
    assert "******3210" in caplog.text
