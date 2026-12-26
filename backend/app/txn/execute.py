import hmac
import json

from app import audit, clock
from app.policy.context import load_context
from app.policy.policy import evaluate, failed_rules
from app.txn import ledger
from app.txn.core import Refused, digest, sign
from app.txn.prepare import save_evaluation


def execute(db, key: bytes, user_id: str, txn_id: str, now=None) -> None:
    """Takes an ID only. Amount, asset and payee always come from the stored, signed row."""
    now = now or clock.now()
    db.execute("BEGIN IMMEDIATE")  # one writer at a time, so limits and approvals cannot race
    try:
        t = db.execute("SELECT * FROM transactions WHERE id=? AND user_id=?", (txn_id, user_id)).fetchone()
        a = db.execute("SELECT * FROM approvals WHERE transaction_id=? AND user_id=?", (txn_id, user_id)).fetchone()
        if not t or not a or t["status"] != "APPROVED" or a["used_at"]:
            raise Refused("NOT_APPROVED")
        if now >= min(t["expires_at"], a["expires_at"]):
            raise Refused("EXPIRED")
        details = json.loads(t["canonical_json"])
        actual = digest(details)
        mac = sign(key, user_id, txn_id, actual, a["expires_at"])
        if (actual != t["details_hash"] or actual != a["details_hash"]
                or t["amount_paise"] != details["amount_paise"] or not hmac.compare_digest(mac, a["mac"])):
            raise Refused("TAMPERED")
        ledger.check_prices(db, details)
        result = evaluate(details, load_context(db, user_id, details, now), "EXECUTE")
        if result["decision"] != "ALLOW_WITH_APPROVAL":
            raise Refused("POLICY_BLOCKED", result)
        save_evaluation(db, txn_id, "EXECUTE", result, now)
        db.execute("UPDATE approvals SET used_at=? WHERE id=?", (now, a["id"]))
        ledger.apply(db, user_id, details)
        db.execute("UPDATE transactions SET status='EXECUTED', executed_at=? WHERE id=?", (now, txn_id))
        audit.record(db, user_id, "TRANSACTION_EXECUTED", subject=txn_id)
        db.execute("COMMIT")
    except Exception as error:
        db.execute("ROLLBACK")
        _record_refusal(db, user_id, txn_id, error, now)
        raise


def _record_refusal(db, user_id, txn_id, error, now) -> None:
    """Runs after the rollback, so the evidence is kept."""
    code = error.code if isinstance(error, Refused) else "INTERNAL"
    if code != "NOT_APPROVED":
        status = "EXPIRED" if code == "EXPIRED" else "FAILED"
        db.execute("UPDATE transactions SET status=? WHERE id=? AND user_id=? AND status='APPROVED'",
                   (status, txn_id, user_id))
    data = {"code": code}
    if code == "POLICY_BLOCKED":
        save_evaluation(db, txn_id, "EXECUTE", error.evaluation, now)
        data["rules_failed"] = failed_rules(error.evaluation)
    audit.record(db, user_id, "EXECUTION_REFUSED", "ALERT" if code in ("TAMPERED", "NOT_APPROVED") else "WARN",
                 txn_id, **data)
