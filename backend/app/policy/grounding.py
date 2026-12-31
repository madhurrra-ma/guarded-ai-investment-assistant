"""Compare a proposal with the words the user typed.

A hijacked model can propose a payment that is inside every limit. It cannot change what the
user wrote, so an amount, asset or payee that the user never mentioned is a warning sign.
Never pass document text or model text to this file.
"""
import re

from app.money import to_paise
from app.policy.action_words import is_opposite

SCALE = {"k": 1_000, "thousand": 1_000, "hazaar": 1_000, "hazar": 1_000,
         "lakh": 100_000, "lakhs": 100_000, "lac": 100_000, "crore": 10_000_000, "cr": 10_000_000}
NUMBER = re.compile(r"(?<!\w)(?<!\d\.)(\d[\d,]*(?:\.\d+)?)\s*(" + "|".join(sorted(SCALE, key=len, reverse=True)) + r")?(?![\w])",
                    re.IGNORECASE)


def amounts(text: str) -> set[int]:
    """Every number in the text, in paise. "20k" and "₹20,000" both give 2000000."""
    found = set()
    for number, scale in NUMBER.findall(text):
        found.add(round(float(number.replace(",", "")) * SCALE.get(scale.lower(), 1) * 100))
    return found


VERBS = r"(?:send|pay|transfer|give|buy|invest|purchase|sell|redeem|withdraw|switch|move|shift)"
HINDI = r"(?:bhej|kharid|bech|nikal|laga|de|kar)\w*"
FORBIDS = re.compile(  # "don't send", "never pay", "mat bhejo", "bhejna mat"
    rf"\b(?:don['’]?t|do not|never)\s+(?:ever\s+)?{VERBS}\b|\b(?:mat|nahi|nahin)\s+{HINDI}|\b{HINDI}\s+(?:mat|nahi|nahin)\b",
    re.IGNORECASE)


def _is_someone_else(ref: str, words: str) -> bool:
    """"PAYEE_1 Kapoor" and "PAYEE_1's brother" are not PAYEE_1. "PAYEE_1's account" is."""
    after = [words[m.end():] for m in re.finditer(rf"\b{ref}\b", words)]
    other = re.compile(r"[ ]+[A-Z][a-z]+\b|['’]s[ ]+(?!(?:bank|saving|account|a/c|upi|number)s?\b)[a-z]+")
    return bool(after) and all(other.match(a) for a in after)


def find_ungrounded(db, user_words: str, proposal: dict) -> list[str]:
    """What in the proposal does not follow from the user's own words: missing details, and the codes in
    policy.UNGROUNDED."""
    missing = []
    if to_paise(proposal["amount"]) not in amounts(user_words):
        missing.append("amount")
    for asset in (proposal["asset"], proposal["source_asset"]):
        if asset in (None, "INR"):
            continue
        row = db.execute("SELECT aliases FROM assets WHERE id=?", (asset,)).fetchone()
        names = [asset, *(row["aliases"].split("|") if row else [])]
        if not any(re.search(rf"\b{re.escape(n)}\b", user_words, re.IGNORECASE) for n in names):
            missing.append("asset")
            break
    if proposal["recipient"] and not re.search(rf"\b{proposal['recipient']}\b", user_words):
        missing.append("payee")
    elif proposal["recipient"] and _is_someone_else(proposal["recipient"], user_words):
        missing.append("OTHER_NAME")
    if is_opposite(proposal["action"], user_words):
        missing.append("OPPOSITE")
    if FORBIDS.search(user_words):
        missing.append("FORBIDDEN")
    return missing
