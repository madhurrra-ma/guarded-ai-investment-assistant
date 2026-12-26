"""Remove private details from text before the model sees it."""
import re
import unicodedata

# Cyrillic and Greek letters that look like Latin ones.
LOOKALIKES = str.maketrans("АВЕКМНОРСТХаеорсухіјѕΑΒΕΗΙΚΜΝΟΡΤΧΥΖοαν", "ABEKMHOPCTXaeopcyxijsABEHIKMNOPTXYZoav")

PATTERNS = [  # order matters: the specific ones come first
    ("EMAIL", r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b"),
    ("UPI", r"\b[\w.-]{2,}@[A-Za-z]{2,}\b"),
    ("PAN", r"\b[A-Z]{5}[0-9]{4}[A-Z]\b"),
    ("PAN", r"(?-i:\b[A-Z]{5}[ .-]?[0-9]{4}[ .-]?[A-Z]\b)"),  # spaced out. Capitals only: "nifty 5000 a month"
    ("IFSC", r"\b[A-Z]{4}0[A-Z0-9]{6}\b"),
    ("PHONE", r"(?<!\d)(?:\+?91[\s-]?)?[6-9]\d{4}[\s-]?\d{5}(?!\d)"),
    ("PHONE", r"(?<!\d)[6-9](?:[ .-]?\d){9}(?![ .-]?\d)"),  # 98 76 54 32 10
    ("AADHAAR", r"(?<!\d)\d{4}[\s-]?\d{4}[\s-]?\d{4}(?!\d)"),
    ("NUMBER", r"(?<!\d)\d{9,18}(?!\d)"),
]


def plain(text: str) -> str:
    """Undo disguises, so that later checks and the model read what a person would see.

    Removes invisible characters, turns digits of every script into 0-9, and replaces lookalike letters in words
    that also contain Latin letters. Words written fully in another script are left alone.
    """
    text = "".join(c for c in unicodedata.normalize("NFKC", text) if unicodedata.category(c) != "Cf")
    text = "".join(str(unicodedata.decimal(c)) if unicodedata.category(c) == "Nd" else c for c in text)
    return re.sub(r"\w+", lambda w: w[0].translate(LOOKALIKES) if re.search("[A-Za-z]", w[0]) else w[0], text)


def payee_refs(db, user_id) -> dict[str, dict]:
    """PAYEE_1, PAYEE_2... in a fixed order, so a reference means the same payee every time."""
    rows = db.execute("SELECT id, name, account_last4 FROM payees "
                      "WHERE user_id=? AND is_active=1 ORDER BY rowid", (user_id,)).fetchall()
    return {f"PAYEE_{i}": dict(r) for i, r in enumerate(rows, 1)}


def redact(text: str, payees: dict[str, dict], user_name: str) -> tuple[str, list[str]]:
    """Return the safe text and the kinds of private detail removed."""
    text, found = plain(text), []
    names = [(p["name"], ref) for ref, p in payees.items()] + [(user_name, "[USER]")]
    for name, token in sorted(names, key=lambda n: -len(n[0])):
        text = re.sub(rf"\b{re.escape(name)}\b", token, text, flags=re.IGNORECASE)
    for kind, pattern in PATTERNS:
        text, count = re.subn(pattern, f"[{kind}]", text, flags=re.IGNORECASE)
        if count and kind not in found:
            found.append(kind)
    return text, found
