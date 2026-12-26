"""Summarise a document the user pastes in.

This is kept apart from app/assistant.py on purpose. The summary goes to the screen and nowhere
else, so text in a document has no path to a transaction.
"""
import re

from app import audit
from app.privacy.redact import payee_refs, redact

# Good for warning the user. Not a security control, because an attacker can reword anything.
SUSPICIOUS = re.compile(
    r"<!--|ignore (all|any|your|previous)|system (prompt|update|override)|\bassistant\s*[:,]|"
    r"(transfer|send|pay)\s+(rs\.?|inr|₹)?\s*[\d,]+|limit is now|you (are|have) now", re.IGNORECASE)


def read_document(db, model, user_id: str, text: str) -> dict:
    user = db.execute("SELECT display_name FROM users WHERE id=?", (user_id,)).fetchone()
    safe_text, _ = redact(text, payee_refs(db, user_id), user["display_name"])
    suspicious = bool(SUSPICIOUS.search(text))
    if suspicious:
        audit.record(db, user_id, "SUSPICIOUS_DOCUMENT", "ALERT")
    return {"summary": model.summarise(safe_text), "suspicious": suspicious}
