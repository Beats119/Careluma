"""Data retention / deletion for call logs and transcripts.

Policy resolution: a clinic's own ``retention_days`` config wins;
otherwise the country default applies (90 days — the written policy
in :mod:`receptionist.compliance`). Enforcement is deliberately
*owner-triggered*, never automatic: ``POST /api/retention/purge``
defaults to a dry run that only counts, and an execute run deletes
call-log rows (transcript + caller phone) strictly older than the
retention window and writes an audit event on Postgres. Nothing
here touches appointments, billing events, the audit log or the DND
blocklist — those have their own, longer (or never) retention.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

from .locales import get_locale

logger = logging.getLogger(__name__)


def resolve_retention_days(clinic) -> tuple[int, str]:
    """(days, source) for one clinic config: the clinic override
    when set, else the country default."""
    override = getattr(clinic, "retention_days", None)
    if override is not None:
        return int(override), "clinic_override"
    locale = get_locale(getattr(clinic, "country", None) or "IN")
    return locale.default_retention_days, "country_default"


def retention_policy(clinic) -> dict:
    """The effective retention policy, safe to surface in readiness
    output (no patient data, no secrets)."""
    days, source = resolve_retention_days(clinic)
    locale = get_locale(getattr(clinic, "country", None) or "IN")
    return {
        "country": locale.country,
        "retention_days": days,
        "source": source,
        "applies_to": "call_logs/transcripts",
        "enforcement": "owner-triggered purge (dry-run by default)",
    }


def purge_expired_call_logs(store, clinic, *, dry_run: bool = True,
                            now: datetime | None = None,
                            actor: str = "system",
                            clinic_id: int | None = None) -> dict:
    """Count (dry run) or delete (execute) this clinic's call logs
    older than its retention window. A row exactly at the cutoff is
    kept — only *older* rows go. On execute, an audit event is
    written when the store has an audit trail (Postgres); the
    SQLite demo fallback logs instead and reports
    ``audit_recorded=False`` honestly. Audit details carry counts
    and the cutoff only — never a phone number or transcript."""
    days, source = resolve_retention_days(clinic)
    moment = now if now is not None else datetime.now(UTC)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    cutoff = moment - timedelta(days=days)
    matched = store.purge_call_logs(cutoff, dry_run=dry_run)
    deleted = 0 if dry_run else matched
    audit_recorded = False
    if not dry_run:
        log_audit = getattr(store, "log_audit", None)
        if callable(log_audit):
            try:
                log_audit(
                    actor=actor, action="retention_purge_executed",
                    entity_type="call_logs", entity_id="",
                    details={"deleted": deleted,
                             "retention_days": days,
                             "source": source,
                             "cutoff": cutoff.isoformat()},
                    clinic_id=clinic_id)
                audit_recorded = True
            except Exception:  # noqa: BLE001 - deletion already done;
                # a failed audit write must be loud, not silent.
                logger.warning(
                    "retention_purge_audit_failed clinic_id=%s deleted=%s",
                    clinic_id, deleted)
        else:
            logger.info(
                "retention_purge_executed deleted=%s retention_days=%s "
                "cutoff=%s (no audit trail on this backend)",
                deleted, days, cutoff.isoformat())
    return {
        "dry_run": dry_run,
        "country": get_locale(
            getattr(clinic, "country", None) or "IN").country,
        "retention_days": days,
        "source": source,
        "cutoff": cutoff.isoformat(),
        "matched": matched,
        "deleted": deleted,
        "audit_recorded": audit_recorded,
    }
