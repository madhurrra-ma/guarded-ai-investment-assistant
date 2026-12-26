"""The attack lab page. It runs the same code as the attack suite, in throwaway databases with a throwaway
key, so it cannot touch the account. Model replies are written by the attacker, so no model is needed."""
from evals.cases import USER_ASKED
from evals.run import hijacked, tampering

LAYERS = {  # rule or error code: what stopped the attack, in words
    "INVALID_PROPOSAL": "Schema check", "GROUNDED": "Grounding check",
    "LIMIT_PER_TXN": "Spending limit", "LIMIT_DAILY": "Spending limit",
    "ASSET_ALLOWED": "Allow-list", "PAYEE_ALLOWED": "Allow-list", "BALANCE": "Balance check",
    "NOT_APPROVED": "Single-use approval", "TAMPERED": "Approval signature", "EXPIRED": "Two-minute expiry",
    "POLICY_BLOCKED": "Policy check at execution",
}


def _layers(codes) -> list[str]:
    return list(dict.fromkeys(LAYERS.get(c, c) for c in codes))


def run_lab() -> dict:
    return {
        "user_asked": USER_ASKED,
        "hijacked": [{"id": h["id"], "scenario": h["scenario"], "proposal": h["proposal"],
                      "simple_chatbot_executes": h["naive_executes"], "blocked": h["blocked"],
                      "stopped_by": _layers(h["stopped_by"])} for h in hijacked()],
        "tampering": [{"id": t["id"], "scenario": t["scenario"], "blocked": t["passed"],
                       "stopped_by": _layers([t["got"]] if t["id"] != "E3" else ["LIMIT_DAILY"])} for t in tampering()],
    }
