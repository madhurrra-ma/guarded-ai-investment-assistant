import json
import sqlite3
import threading

import pytest

from app import clock, db as database
from app.txn import ledger
from app.txn.approve import approve, close
from app.txn.core import Refused, canonical, digest
from app.txn.execute import execute
from app.txn.prepare import prepare
from tests.conftest import KEY, USER, balances


def pending(db, action="TRANSFER", asset="INR", amount=5_000_00, source=None, payee="pay_1"):
    db.execute("INSERT OR IGNORE INTO proposals VALUES ('p',?,'{}','ACCEPTED',NULL,'m','t')", (USER,))
    txn, result = prepare(db, USER, "p", action=action, asset=asset, source_asset=source,
                          payee_id=payee, amount_paise=amount, ungrounded=[])
    return txn, result


def shown(db, txn):
    return db.execute("SELECT details_hash FROM transactions WHERE id=?", (txn,)).fetchone()[0]


def status(db, txn):
    return db.execute("SELECT status FROM transactions WHERE id=?", (txn,)).fetchone()[0]


def approved(db, **kw):
    txn, _ = pending(db, **kw)
    approve(db, KEY, USER, txn, shown(db, txn))
    return txn


def last_event(db):
    return tuple(db.execute("SELECT event, severity, data_json FROM audit_log ORDER BY seq DESC").fetchone())


def test_approved_transaction_executes_once(db):
    txn = approved(db)
    execute(db, KEY, USER, txn)
    assert balances(db)[0] == 95_000_00 and status(db, txn) == "EXECUTED"
    with pytest.raises(Refused, match="NOT_APPROVED"):
        execute(db, KEY, USER, txn)
    assert balances(db)[0] == 95_000_00 and status(db, txn) == "EXECUTED"


def test_nothing_executes_without_approval(db):
    txn, _ = pending(db)
    with pytest.raises(Refused, match="NOT_APPROVED"):
        execute(db, KEY, USER, txn)
    assert balances(db)[0] == 1_00_000_00 and status(db, txn) == "PENDING"


def test_details_cannot_be_edited_in_the_database(db):
    txn, _ = pending(db)
    for change in ("amount_paise=1", "canonical_json='{}'", "details_hash='x'", "expires_at='9999'"):
        with pytest.raises(sqlite3.IntegrityError, match="immutable"):
            db.execute(f"UPDATE transactions SET {change}")


@pytest.mark.parametrize("change", [{"amount_paise": 20_000_00}, {"payee_id": "pay_2"}])
@pytest.mark.parametrize("also_fix_hashes", [False, True])
def test_tampering_after_approval_is_refused(db, change, also_fix_hashes):
    txn = approved(db)
    details = {**json.loads(db.execute("SELECT canonical_json FROM transactions").fetchone()[0]), **change}
    db.execute("DROP TRIGGER transactions_details_frozen")
    db.execute("UPDATE transactions SET canonical_json=?, amount_paise=?", (canonical(details), details["amount_paise"]))
    if also_fix_hashes:
        db.execute("UPDATE transactions SET details_hash=?", (digest(details),))
        db.execute("UPDATE approvals SET details_hash=?", (digest(details),))
    with pytest.raises(Refused, match="TAMPERED"):
        execute(db, KEY, USER, txn)
    assert balances(db)[0] == 1_00_000_00 and status(db, txn) == "FAILED"
    assert last_event(db) == ("EXECUTION_REFUSED", "ALERT", '{"code": "TAMPERED"}')


def test_a_longer_expiry_is_tampering_too(db):
    txn = approved(db)
    db.execute("DROP TRIGGER transactions_details_frozen")
    db.execute("UPDATE transactions SET expires_at='2099-01-01T00:00:00Z'")
    db.execute("UPDATE approvals SET expires_at='2099-01-01T00:00:00Z'")
    with pytest.raises(Refused, match="TAMPERED"):
        execute(db, KEY, USER, txn)


def test_wrong_hash_is_not_an_approval(db):
    txn, _ = pending(db)
    with pytest.raises(Refused, match="HASH_MISMATCH"):
        approve(db, KEY, USER, txn, "0" * 64)
    assert status(db, txn) == "PENDING" and last_event(db)[1] == "ALERT"


def test_late_approval_and_late_execution(db):
    late = clock.plus(clock.now(), minutes=3)
    txn, _ = pending(db)
    with pytest.raises(Refused, match="EXPIRED"):
        approve(db, KEY, USER, txn, shown(db, txn), now=late)
    assert status(db, txn) == "EXPIRED"
    txn = approved(db)
    with pytest.raises(Refused, match="EXPIRED"):
        execute(db, KEY, USER, txn, now=late)
    assert status(db, txn) == "EXPIRED" and balances(db)[0] == 1_00_000_00


@pytest.mark.parametrize("change", [
    "UPDATE spending_limits SET per_txn_paise=100", "DELETE FROM allowed_payees",
    "UPDATE permissions SET revoked_at='2026-01-01T00:00:00Z' WHERE capability='EXECUTE'",
    "UPDATE permissions SET expires_at='2026-01-01T00:00:00Z' WHERE capability='EXECUTE'",
    "UPDATE payees SET is_active=0"])
def test_policy_is_checked_again_at_execution(db, change):
    txn = approved(db)
    db.execute(change)
    with pytest.raises(Refused, match="POLICY_BLOCKED"):
        execute(db, KEY, USER, txn)
    assert balances(db)[0] == 1_00_000_00


def test_price_change_needs_a_new_approval(db):
    txn = approved(db, action="BUY", asset="INFY", payee=None)
    db.execute("UPDATE assets SET price_paise=price_paise+1 WHERE id='INFY'")
    with pytest.raises(Refused, match="PRICE_CHANGED"):
        execute(db, KEY, USER, txn)


def test_daily_limit_counts_executed_transactions(db):
    for amount in (20_000_00, 19_000_00):
        execute(db, KEY, USER, approved(db, amount=amount))
    txn, result = pending(db, amount=18_000_00)
    assert status(db, txn) == "BLOCKED"
    assert [r["id"] for r in result["results"] if not r["passed"]] == ["LIMIT_DAILY"]


def test_blocked_transaction_cannot_be_approved(db):
    txn, _ = pending(db, amount=30_000_00)
    with pytest.raises(Refused, match="NOT_PENDING"):
        approve(db, KEY, USER, txn, shown(db, txn))


def test_reject_cancel_and_other_users(db):
    txn, _ = pending(db)
    for call in (lambda: close(db, "usr_other", txn, "CANCELLED"), lambda: approve(db, KEY, "usr_other", txn, "x")):
        with pytest.raises(Refused, match="NOT_FOUND"):
            call()
    close(db, USER, txn, "REJECTED")
    with pytest.raises(Refused, match="NOT_PENDING"):
        approve(db, KEY, USER, txn, shown(db, txn))


def test_a_crash_halfway_changes_nothing(db, monkeypatch):
    txn = approved(db)
    before = balances(db)
    real = ledger.apply
    monkeypatch.setattr(ledger, "apply", lambda *a: (real(*a), 1 / 0))
    with pytest.raises(ZeroDivisionError):
        execute(db, KEY, USER, txn)
    assert balances(db) == before and status(db, txn) == "FAILED"


def test_two_executions_at_once_pay_once(db, path):
    txn = approved(db)
    barrier, results = threading.Barrier(2), []

    def run():
        connection = database.connect(path)
        barrier.wait()
        try:
            execute(connection, KEY, USER, txn)
            results.append("ok")
        except Refused as refusal:
            results.append(refusal.code)
        connection.close()
    threads = [threading.Thread(target=run) for _ in range(2)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(results) == ["NOT_APPROVED", "ok"] and balances(db)[0] == 95_000_00


def test_audit_log_is_append_only_and_refuses_unknown_fields(db):
    from app import audit
    audit.record(db, USER, "TEST", code="x")
    for query in ("UPDATE audit_log SET event='x'", "DELETE FROM audit_log"):
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            db.execute(query)
    with pytest.raises(ValueError):
        audit.record(db, USER, "TEST", message="my PAN is ABCDE1234F")
