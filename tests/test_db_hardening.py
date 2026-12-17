"""Store hardening: races, unwritable database, bad inputs.

Written FIRST (TDD). The race tests failed against v0.1 (check-then-
insert with no lock/transaction); the degraded-mode tests failed
because v0.1 crashed on an unwritable database path.
"""

from __future__ import annotations

import threading
from datetime import timedelta

import pytest

from receptionist.db import ConflictError, DatabaseUnavailableError, Store
from tests.conftest import book, next_working_day


def test_double_booking_race_same_store(store):
    """Two threads racing for the same doctor+slot: exactly one wins."""
    slot = next_working_day()
    results: list = []
    errors: list = []

    def attempt(name):
        try:
            appt = book(store, "Dr. Ananya Rao", slot, name=name,
                        phone="9000000001" if name == "A" else "9000000002")
            results.append(("ok", appt.id))
        except ConflictError:
            results.append(("conflict", None))
        except Exception as exc:  # noqa: BLE001 - a thread dying
            # silently would look like a flaky test; fail loudly.
            errors.append(exc)

    threads = [threading.Thread(target=attempt, args=(n,)) for n in ("A", "B")]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    assert sorted(r[0] for r in results) == ["conflict", "ok"]
    assert len(store.list_appointments(status="booked")) == 1


def test_double_booking_race_two_connections(tmp_path):
    """Two separate Store objects (two connections, same file) racing:
    the database transaction must still let only one win."""
    path = tmp_path / "race.db"
    first, second = Store(path), Store(path)
    slot = next_working_day()
    results: list = []
    errors: list = []

    def attempt(store, name):
        try:
            appt = book(store, "Dr. Ananya Rao", slot, name=name)
            results.append(("ok", appt.id))
        except ConflictError:
            results.append(("conflict", None))
        except Exception as exc:  # noqa: BLE001 - fail loudly, see above
            errors.append(exc)

    threads = [threading.Thread(target=attempt, args=(s, n))
               for s, n in ((first, "A"), (second, "B"))]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    assert sorted(r[0] for r in results) == ["conflict", "ok"]
    assert len(Store(path).list_appointments(status="booked")) == 1


def test_reschedule_race_same_store(store):
    slot = next_working_day()
    first = book(store, "Dr. Ananya Rao", slot, name="A")
    second = book(store, "Dr. Ananya Rao", slot + timedelta(hours=1), name="B")
    target = slot + timedelta(hours=1)
    results: list = []
    errors: list = []

    def attempt(appt_id):
        try:
            store.reschedule_appointment(
                appt_id, target, target + timedelta(minutes=30))
            results.append("ok")
        except ConflictError:
            results.append("conflict")
        except Exception as exc:  # noqa: BLE001 - fail loudly, see above
            errors.append(exc)

    # Moving A onto B's slot must conflict; moving B onto its own slot
    # (same time) must succeed — run them at once to prove the lock.
    # Repeat the race: a one-off pass can hide a threading bug.
    for _ in range(25):
        results.clear()
        errors.clear()
        threads = [threading.Thread(target=attempt, args=(first.id,)),
                   threading.Thread(target=attempt, args=(second.id,))]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert errors == []
        assert sorted(results) == ["conflict", "ok"]


def test_store_on_directory_path_degrades_gracefully(tmp_path):
    store = Store(tmp_path)  # a directory, not a file
    assert store.degraded is True
    assert store.degraded_reason
    # It still works — in memory — so calls are not dropped.
    slot = next_working_day()
    appt = book(store, "Dr. Ananya Rao", slot)
    assert store.get_appointment(appt.id) is not None


def test_store_on_unwritable_path_without_fallback_raises(tmp_path):
    with pytest.raises(DatabaseUnavailableError, match="Cannot open database"):
        Store(tmp_path, allow_fallback=False)


def test_store_parent_is_a_file_degrades(tmp_path):
    blocker = tmp_path / "blocker"
    blocker.write_text("not a directory")
    store = Store(blocker / "clinic.db")
    assert store.degraded is True
    assert book(store, "Dr. Ananya Rao", next_working_day()) is not None


def test_create_appointment_rejects_end_before_start(store):
    slot = next_working_day()
    with pytest.raises(ValueError, match="before its end"):
        store.create_appointment("A", "9000000001", "Dr. Ananya Rao", "X",
                                 slot + timedelta(minutes=30), slot)


def test_reschedule_unknown_id_fails(store):
    slot = next_working_day()
    with pytest.raises(ValueError, match="No appointment"):
        store.reschedule_appointment(9999, slot, slot + timedelta(minutes=30))


def test_double_cancel_returns_none(store):
    appt = book(store, "Dr. Ananya Rao", next_working_day())
    assert store.cancel_appointment(appt.id) is not None
    assert store.cancel_appointment(appt.id) is None
