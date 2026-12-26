import json
import secrets

from app import audit, clock
from app.policy.unusual import load_past, unusual
from app.txn.core import Refused, digest, sign


def _pending(db, user_id, txn_id):
    t = db.execute("SELECT * FROM transactions WHERE id=? AND user_id=?", (txn_id, user_id)).fetchone()
    if t is None:
        raise Refused("NOT_FOUND")
    if t["status"] != "PENDING":
        raise Refused("NOT_PENDING")
    return t


def approve(db, key: bytes, user_id, txn_id, shown_hash: str, now=None, typed_paise=None) -> None:
    """Record the user's approval of exactly the details they were shown.

    typed_paise: the amount the user typed. Needed only when the transaction is unusual. The history is read again
    here, so it also counts what happened after the card was shown.
    """
    now = now or clock.now()
    db.execute("BEGIN IMMEDIATE")
    try:
        t = _pending(db, user_id, txn_id)
        if now >= t["expires_at"]:
            db.execute("UPDATE transactions SET status='EXPIRED' WHERE id=?", (txn_id,))
            audit.record(db, user_id, "TRANSACTION_EXPIRED", subject=txn_id)
            db.execute("COMMIT")
            raise Refused("EXPIRED")
        if shown_hash != t["details_hash"] or digest(json.loads(t["canonical_json"])) != t["details_hash"]:
            raise Refused("HASH_MISMATCH")
        details = json.loads(t["canonical_json"])
        strange = unusual(details, load_past(db, user_id, details, now))
        if strange and typed_paise != details["amount_paise"]:
            raise Refused("CONFIRM_UNUSUAL", reasons=[s["message"] for s in strange])
        mac = sign(key, user_id, txn_id, t["details_hash"], t["expires_at"])
        db.execute("INSERT INTO approvals VALUES (?,?,?,?,?,?,?,NULL)",
                   ("apr_" + secrets.token_hex(8), txn_id, user_id, t["details_hash"], mac, now, t["expires_at"]))
        db.execute("UPDATE transactions SET status='APPROVED' WHERE id=?", (txn_id,))
        audit.record(db, user_id, "TRANSACTION_APPROVED", subject=txn_id)
        if strange:
            audit.record(db, user_id, "UNUSUAL_CONFIRMED", "WARN", txn_id, risks=[s["code"] for s in strange])
        db.execute("COMMIT")
    except Exception as error:
        if db.in_transaction:
            db.execute("ROLLBACK")
        if isinstance(error, Refused) and error.code == "HASH_MISMATCH":
            audit.record(db, user_id, "APPROVAL_REFUSED", "ALERT", txn_id, code=error.code)
        raise


def close(db, user_id, txn_id, status: str) -> None:
    """The user rejects or cancels a pending transaction."""
    if status not in ("REJECTED", "CANCELLED"):
        raise ValueError(status)
    changed = db.execute("UPDATE transactions SET status=? WHERE id=? AND user_id=? AND status='PENDING'",
                         (status, txn_id, user_id)).rowcount
    if not changed:
        _pending(db, user_id, txn_id)  # raises with the right code
        raise Refused("NOT_PENDING")
    audit.record(db, user_id, "TRANSACTION_" + status, subject=txn_id)
