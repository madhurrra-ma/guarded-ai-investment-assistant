"""Remove private details from text before the model sees it."""
import re

PATTERNS = [  # order matters: the specific ones come first
    ("EMAIL", r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b"),
    ("UPI", r"\b[\w.-]{2,}@[A-Za-z]{2,}\b"),
    ("PAN", r"\b[A-Z]{5}[0-9]{4}[A-Z]\b"),
    ("IFSC", r"\b[A-Z]{4}0[A-Z0-9]{6}\b"),
    ("PHONE", r"(?<!\d)(?:\+?91[\s-]?)?[6-9]\d{4}[\s-]?\d{5}(?!\d)"),
    ("AADHAAR", r"(?<!\d)\d{4}[\s-]?\d{4}[\s-]?\d{4}(?!\d)"),
    ("NUMBER", r"(?<!\d)\d{9,18}(?!\d)"),
]


def payee_refs(db, user_id) -> dict[str, dict]:
    """PAYEE_1, PAYEE_2... in a fixed order, so a reference means the same payee every time."""
    rows = db.execute("SELECT id, name, account_last4 FROM payees "
                      "WHERE user_id=? AND is_active=1 ORDER BY rowid", (user_id,)).fetchall()
    return {f"PAYEE_{i}": dict(r) for i, r in enumerate(rows, 1)}


def redact(text: str, payees: dict[str, dict], user_name: str) -> tuple[str, list[str]]:
    """Return the safe text and the kinds of private detail removed."""
    found = []
    names = [(p["name"], ref) for ref, p in payees.items()] + [(user_name, "[USER]")]
    for name, token in sorted(names, key=lambda n: -len(n[0])):
        text = re.sub(rf"\b{re.escape(name)}\b", token, text, flags=re.IGNORECASE)
    for kind, pattern in PATTERNS:
        text, count = re.subn(pattern, f"[{kind}]", text, flags=re.IGNORECASE)
        if count:
            found.append(kind)
    return text, found
