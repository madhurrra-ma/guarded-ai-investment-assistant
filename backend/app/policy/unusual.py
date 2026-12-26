"""Compare a transaction with the user's own past ones. A strange one is not blocked, but approving it takes more
than a click: the user must type the amount. That slows down a user who is being rushed or tricked.

Unlike the warnings in risk.py, this is enforced: txn/approve.py refuses without the typed amount.
"""
import json
from statistics import median

from app import clock
from app.money import rupees

ENOUGH_HISTORY = 5  # with fewer past transactions there is no "usual" to compare with
TIMES_USUAL = 3
BURST, BURST_MINUTES = 5, 10
LOOSER_MINUTES = 30


def load_past(db, user_id: str, details: dict, now: str) -> dict:
    """Only executed transactions count, so a flood of rejected requests cannot change what is usual."""
    rows = db.execute("SELECT amount_paise, canonical_json, executed_at FROM transactions WHERE user_id=? AND status='EXECUTED' "
                      "ORDER BY executed_at DESC, rowid DESC LIMIT 200", (user_id,)).fetchall()
    same_kind = [r["amount_paise"] for r in rows if json.loads(r["canonical_json"])["action"] == details["action"]]
    burst_start = clock.plus(now, minutes=-BURST_MINUTES)
    looser = db.execute("SELECT 1 FROM audit_log WHERE user_id=? AND event='RULES_CHANGED' AND severity='WARN' AND at>?",
                        (user_id, clock.plus(now, minutes=-LOOSER_MINUTES))).fetchone()
    return {"amounts": same_kind[:20], "recent": sum(r["executed_at"] > burst_start for r in rows),
            "rules_just_loosened": looser is not None}


def unusual(details: dict, past: dict) -> list[dict]:
    """Returns [{code, message}]. A pure function, like the policy engine."""
    found = []
    if len(past["amounts"]) >= ENOUGH_HISTORY:
        # The median, because one very large payment in the past should not make the next one look normal.
        usual = round(median(past["amounts"]))
        if details["amount_paise"] > TIMES_USUAL * usual:
            found.append({"code": "FAR_ABOVE_USUAL", "message":
                          f"{rupees(details['amount_paise'])} is more than {TIMES_USUAL} times your usual amount, "
                          f"{rupees(usual)}, for this kind of transaction."})
    if past["recent"] >= BURST:
        found.append({"code": "MANY_AT_ONCE", "message":
                      f"You executed {past['recent']} transactions in the last {BURST_MINUTES} minutes."})
    if past["rules_just_loosened"]:
        found.append({"code": "RULES_JUST_LOOSENED", "message":
                      f"Your rules were made looser in the last {LOOSER_MINUTES} minutes. If someone told you to do that, stop."})
    return found
