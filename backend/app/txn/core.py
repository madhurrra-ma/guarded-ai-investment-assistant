"""Hashing and signing of transaction details."""
import hashlib
import hmac
import json


class Refused(Exception):
    """Raised with an error code when a transaction may not continue.

    evaluation: the failed policy check, when the code is POLICY_BLOCKED.
    reasons: what is strange about it, when the code is CONFIRM_UNUSUAL.
    """

    def __init__(self, code: str, evaluation: dict | None = None, reasons=()):
        super().__init__(code)
        self.code = code
        self.evaluation = evaluation
        self.reasons = list(reasons)


def canonical(details: dict) -> str:
    return json.dumps(details, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def digest(details: dict) -> str:
    return hashlib.sha256(canonical(details).encode("utf-8")).hexdigest()


def sign(key: bytes, user_id: str, txn_id: str, details_hash: str, expires_at: str) -> str:
    message = "\n".join(["approve-v1", user_id, txn_id, details_hash, expires_at])
    return hmac.new(key, message.encode("utf-8"), hashlib.sha256).hexdigest()
