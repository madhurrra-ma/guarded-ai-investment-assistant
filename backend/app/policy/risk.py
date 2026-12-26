"""Warnings for the approval card. They never block: the policy engine does that. They cover things that are
allowed but worth a second look, including two mistakes that the grounding check cannot catch.
"""
import re

from app import clock
from app.money import rupees
from app.policy.grounding import amounts

LARGE_SHARE = 25  # percent
WORDS = {  # words that suggest each action, in English and Hinglish
    "BUY": r"buy|invest\w*|purchase|put|get|add|kharid\w*|lagao|laga",
    "SELL": r"sell|redeem|withdraw|exit|cash out|bech\w*|nikal\w*",
    "SWITCH": r"switch|move|shift|transfer|swap|badal\w*",
    "TRANSFER": r"send(?:ing)?|pay(?:ing)?|transfer|give|bhej\w*|de do|dedo",
}


def _mentions(action: str, text: str) -> bool:
    return re.search(rf"\b(?:{WORDS[action]})\b", text, re.IGNORECASE) is not None


def names_an_action(text: str) -> bool:
    """False for "Do ₹5,000 on the liquid fund": the user never said whether to buy or sell."""
    return any(_mentions(action, text) for action in WORDS)


def load_facts(db, user_id: str, details: dict, now: str) -> dict:
    """The history that the warnings need. Only executed transactions count."""
    account = db.execute("SELECT id, cash_paise FROM accounts WHERE user_id=?", (user_id,)).fetchone()
    sold = details["source_asset"] or details["asset"]
    held = db.execute("SELECT units_micro FROM holdings WHERE account_id=? AND asset_id=?", (account["id"], sold)).fetchone()
    done = "SELECT COUNT(*) FROM transactions WHERE user_id=? AND status='EXECUTED' AND "
    paid = db.execute(done + "json_extract(canonical_json,'$.payee_id')=?", (user_id, details["payee_id"])).fetchone()[0]
    same = db.execute(done + "executed_at>=? AND " + " AND ".join(
        f"json_extract(canonical_json,'$.{f}') IS ?" for f in ("action", "asset", "source_asset", "payee_id", "requested_paise")),
        (user_id, clock.plus(now, hours=-24), details["action"], details["asset"], details["source_asset"],
         details["payee_id"], details["requested_paise"])).fetchone()[0]
    return {"cash_paise": account["cash_paise"], "units_held_micro": held["units_micro"] if held else 0,
            "times_paid": paid, "same_in_last_day": same}


def risks(details: dict, facts: dict, user_words: str) -> list[dict]:
    """Returns [{code, message}]. A pure function, like the policy engine."""
    action, found = details["action"], []

    def warn(code, message):
        found.append({"code": code, "message": message})

    others = [a for a in WORDS if a != action and _mentions(a, user_words)]
    if others and not _mentions(action, user_words):
        warn("DIRECTION", f"This is a {action.lower()}, but your message sounded like a {others[0].lower()}. Check the action.")
    # "Nifty 50" is a name, not an amount.
    if len(amounts(re.sub(r"\bnifty\s*50\b", "nifty", user_words, flags=re.IGNORECASE))) > 1:
        warn("SEVERAL_AMOUNTS", f"Your message has more than one number. Check that {rupees(details['requested_paise'])} is right.")
    if facts["same_in_last_day"]:
        warn("DUPLICATE", "You already did exactly this in the last 24 hours.")
    if action == "TRANSFER" and not facts["times_paid"]:
        warn("FIRST_PAYMENT", "This is your first payment to this person.")
    if action in ("BUY", "TRANSFER"):
        part, whole, name = details["amount_paise"], facts["cash_paise"], "your cash"
    else:
        part, whole, name = details["units_sold_micro"], facts["units_held_micro"], "what you hold in this investment"
    if whole and part * 100 >= whole * LARGE_SHARE:
        warn("LARGE_SHARE", f"This uses {part * 100 // whole}% of {name}.")
    return found
