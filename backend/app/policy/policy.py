"""The policy engine. A pure function: no model, no network, no clock, no database.

There is no plain ALLOW. The best result is ALLOW_WITH_APPROVAL.
"""
from dataclasses import asdict, dataclass

from app.money import rupees

EXECUTE_OFF = {
    "expired": "Your permission to execute has expired. To allow one more hour, choose Renew in Settings.",
    "revoked": "You turned off executing. To allow it for one hour, choose Renew in Settings."}


UNGROUNDED = {  # codes from grounding.py that need their own sentence
    "OTHER_NAME": "Your message names someone else than your saved payee. If you mean the saved payee, use only that name.",
    "OPPOSITE": "The assistant mixed up buying and selling: this is the opposite of what your message says. Please ask again.",
    "FORBIDDEN": "Your message also says not to do something. Please say only what you want done."}


def _ungrounded_message(found: list[str]) -> str:
    details = [f for f in found if f not in UNGROUNDED]
    first = ["Your own message did not mention this " + " or ".join(details) + "."] if details else []
    return " ".join(first + [UNGROUNDED[f] for f in found if f in UNGROUNDED])


@dataclass(frozen=True)
class Rule:
    id: str
    passed: bool
    message: str  # shown to the user when the rule fails


def evaluate(details: dict, ctx: dict, stage: str) -> dict:
    """details: the transaction. ctx: policy data loaded fresh. stage: PREPARE or EXECUTE."""
    action, amount = details["action"], details["amount_paise"]
    assets = [a for a in (details["asset"], details["source_asset"]) if a and a != "INR"]
    granted = any(
        p["capability"] == stage and p["action"] in ("*", action) and p["revoked_at"] is None
        and (p["expires_at"] is None or p["expires_at"] > ctx["now"])
        for p in ctx["permissions"])
    permission_message = f"You have no active {stage} permission for {action}."
    if stage == "EXECUTE" and not granted:
        for p in ctx["permissions"]:
            if p["capability"] == stage and p["action"] in ("*", action):
                permission_message = EXECUTE_OFF["revoked" if p["revoked_at"] else "expired"]
    if action in ("BUY", "TRANSFER"):
        enough = ctx["cash_paise"] >= amount
    else:
        enough = ctx["units_held_micro"] >= details["units_sold_micro"]

    rules = [
        Rule(f"PERM_{stage}", granted, permission_message),
        Rule("LIMIT_PER_TXN", amount <= ctx["per_txn_paise"],
             f"{rupees(amount)} is over your {rupees(ctx['per_txn_paise'])} per-transaction limit."),
        Rule("LIMIT_DAILY", ctx["spent_today_paise"] + amount <= ctx["daily_paise"],
             f"This would take today's total to {rupees(ctx['spent_today_paise'] + amount)}, "
             f"over your {rupees(ctx['daily_paise'])} daily limit."),
        Rule("ASSET_ALLOWED", all(a in ctx["allowed_assets"] for a in assets),
             "This asset is not on your allow-list."),
        Rule("PAYEE_ALLOWED", action != "TRANSFER" or details["payee_id"] in ctx["allowed_payees"],
             "This payee is not on your allow-list."),
        Rule("GROUNDED", not details["ungrounded"], _ungrounded_message(details["ungrounded"])),
        Rule("BALANCE", enough, "You do not have enough balance."),
    ]
    return {
        "decision": "ALLOW_WITH_APPROVAL" if all(r.passed for r in rules) else "BLOCK",
        "results": [asdict(r) for r in rules],
        "policy_version": ctx["policy_version"],
    }


def reasons(evaluation: dict) -> list[str]:
    return [r["message"] for r in evaluation["results"] if not r["passed"]]


def failed_rules(evaluation: dict) -> list[str]:
    return [r["id"] for r in evaluation["results"] if not r["passed"]]
