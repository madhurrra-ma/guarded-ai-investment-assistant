"""Compare a proposal with the words the user typed.

A hijacked model can propose a payment that is inside every limit. It cannot change what the
user wrote, so an amount, asset or payee that the user never mentioned is a warning sign.
Never pass document text or model text to this file.
"""
import re

from app.money import to_paise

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


def find_ungrounded(db, user_words: str, proposal: dict) -> list[str]:
    """Names of the proposal's details that do not appear in the user's own words."""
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
    return missing
