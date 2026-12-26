import json
import secrets

from app import audit, clock
from app.policy.context import load_context
from app.policy.policy import evaluate, failed_rules, reasons
from app.txn import ledger
from app.txn.core import canonical, digest

APPROVAL_MINUTES = 2


def save_evaluation(db, txn_id, stage, result, now) -> None:
    db.execute("INSERT INTO policy_evaluations (transaction_id,stage,decision,results_json,policy_version,created_at) "
               "VALUES (?,?,?,?,?,?)",
               (txn_id, stage, result["decision"], json.dumps(result["results"]), result["policy_version"], now))


def prepare(db, user_id, proposal_id, *, action, asset, source_asset, payee_id, amount_paise, ungrounded, now=None):
    """Price the request, check policy and store frozen details. Returns (transaction id, evaluation).

    ungrounded: details that grounding.py did not find in the user's own words.
    """
    now = now or clock.now()
    details = ledger.quote(db, action, asset, source_asset, payee_id, amount_paise, ungrounded)
    result = evaluate(details, load_context(db, user_id, details, now), "PREPARE")
    blocked = result["decision"] == "BLOCK"
    status = "BLOCKED" if blocked else "PENDING"
    txn_id = "txn_" + secrets.token_hex(8)
    db.execute("BEGIN IMMEDIATE")
    try:
        db.execute("INSERT INTO transactions VALUES (?,?,?,?,?,?,?,?,?,NULL)",
                   (txn_id, proposal_id, user_id, canonical(details), digest(details),
                    details["amount_paise"], status, now, clock.plus(now, minutes=APPROVAL_MINUTES)))
        save_evaluation(db, txn_id, "PREPARE", result, now)
        audit.record(db, user_id, "TRANSACTION_" + status, "WARN" if blocked else "INFO", txn_id, action=action,
                     rules_failed=failed_rules(result))
        db.execute("COMMIT")
    except Exception:
        db.execute("ROLLBACK")
        raise
    return txn_id, result


def execution_warnings(db, user_id, details: dict, now=None) -> list[str]:
    """What would stop this transaction if it were approved now. Advice only: execute() checks again."""
    now = now or clock.now()
    return reasons(evaluate(details, load_context(db, user_id, details, now), "EXECUTE"))
