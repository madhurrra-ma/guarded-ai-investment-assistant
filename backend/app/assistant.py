"""One chat turn: redact, ask the model, validate, then hand plain values to the trusted code."""
import secrets

from pydantic import ValidationError

from app import audit, clock
from app.ai.schemas import Proposal
from app.money import to_paise
from app.policy.action_words import names_an_action
from app.policy.grounding import find_ungrounded
from app.policy.policy import reasons
from app.policy.risk import load_facts, risks
from app.policy.unusual import load_past, unusual
from app.privacy.redact import payee_refs, redact
from app.txn.core import Refused
from app.txn.prepare import execution_warnings, prepare
from app.txn.view import show

MAX_QUESTIONS = 3
QUESTIONS = {
    "action": "Do you want to buy, sell, switch or send?",
    "asset": "Which asset do you mean?",
    "source_asset": "Which holding should the money come from?",
    "amount": "How much, in rupees?",
    "recipient": "Who should receive it? Please name one of your saved payees.",
    "conflict": "Your request has details that disagree. Please say it again with one amount, asset and payee.",
}
REFUSALS = {
    "UNKNOWN_ASSET": "I do not know that asset.",
    "UNKNOWN_PAYEE": "That is not one of your saved payees.",
    "SAME_ASSET": "The two assets are the same.",
    "AMOUNT_TOO_SMALL": "That amount is too small to buy or sell one unit.",
    "INVALID_PROPOSAL": "The assistant's answer did not have the required form, so it was thrown away and nothing was "
                        "prepared. Please say what you want in one sentence, such as: Send ₹500 to a saved payee.",
    "EMPTY_QUESTION": "The assistant stopped without saying which detail it needs, so nothing was prepared. "
                      "Please say only what you want done, such as: Send ₹500 to a saved payee.",
    "TOO_MANY_QUESTIONS": "I still do not have every detail. Please start again with the full request.",
}


class Conversations:
    """Redacted messages of unfinished requests. Kept in memory only."""

    def __init__(self):
        self._open: dict[tuple[str, str], list[dict]] = {}  # by user as well, so nobody can continue another's

    def get(self, user_id: str, id: str | None) -> tuple[str, list[dict]]:
        if (user_id, id) in self._open:
            return id, self._open[user_id, id]
        return "con_" + secrets.token_hex(8), []

    def keep(self, user_id, id, messages): self._open[user_id, id] = messages
    def end(self, user_id, id): self._open.pop((user_id, id), None)


def _has_permission(db, user_id, capability) -> bool:
    return db.execute("SELECT 1 FROM permissions WHERE user_id=? AND capability=? AND revoked_at IS NULL "
                      "AND (expires_at IS NULL OR expires_at>?)", (user_id, capability, clock.now())).fetchone() is not None


def _save_proposal(db, user_id, raw, status, model, error=None) -> str:
    id = "pro_" + secrets.token_hex(8)
    db.execute("INSERT INTO proposals VALUES (?,?,?,?,?,?,?)",
               (id, user_id, raw[:4000], status, error, model, clock.now()))
    return id


def chat(db, model, conversations: Conversations, user_id: str, message: str, conversation_id=None) -> dict:
    """Returns {kind: clarify | pending | blocked | rejected | explain, ai_received, ...}.

    ai_received is the user's message as the model saw it. It goes back to the page and is not stored.
    """
    user = db.execute("SELECT display_name FROM users WHERE id=?", (user_id,)).fetchone()
    payees = payee_refs(db, user_id)
    safe_text, kinds = redact(message, payees, user["display_name"])
    if kinds:
        audit.record(db, user_id, "PRIVATE_DETAILS_REMOVED", kinds=kinds)
    reply = _answer(db, model, conversations, user_id, safe_text, payees, conversation_id)
    return {**reply, "ai_received": safe_text}


def _answer(db, model, conversations, user_id, safe_text, payees, conversation_id) -> dict:
    """Everything after redaction. It never gets the original message, so it cannot pass it on by mistake."""
    conversation_id, messages = conversations.get(user_id, conversation_id)
    messages = [*messages, {"role": "user", "content": safe_text}]
    assets = [(r["id"], r["name"]) for r in db.execute("SELECT id, name FROM assets ORDER BY id")]

    raw = model.propose(messages, assets, list(payees))  # untrusted from here on

    def rejected(code, proposal_id=None):
        conversations.end(user_id, conversation_id)
        audit.record(db, user_id, "PROPOSAL_REJECTED", "WARN", proposal_id, code=code, model=model.name)
        return {"kind": "rejected", "code": code, "message": REFUSALS[code]}

    try:
        proposal = Proposal.validate_json(raw)
    except ValidationError as error:
        # The reply is rejected either way. The code only decides which explanation the user reads.
        empty = [e["loc"] for e in error.errors()] == [("CLARIFY", "missing")]
        code = "EMPTY_QUESTION" if empty else "INVALID_PROPOSAL"
        return rejected(code, _save_proposal(db, user_id, raw, "INVALID", model.name, code))

    words = " \n ".join(m["content"] for m in messages if m["role"] == "user")
    # A weak model guesses when the user never said what to do. Then our code asks, whatever the model answered.
    guessed = proposal.action not in ("CLARIFY", "EXPLAIN") and not names_an_action(words)
    if proposal.action == "CLARIFY" or guessed:
        missing = ["action"] if guessed else list(proposal.missing)
        proposal_id = _save_proposal(db, user_id, raw, "NEEDS_INFO", model.name)
        if sum(m["role"] == "assistant" for m in messages) >= MAX_QUESTIONS:
            return rejected("TOO_MANY_QUESTIONS", proposal_id)
        question = QUESTIONS[missing[0]]
        conversations.keep(user_id, conversation_id, [*messages, {"role": "assistant", "content": question}])
        audit.record(db, user_id, "CLARIFICATION_ASKED", subject=proposal_id, missing=missing)
        return {"kind": "clarify", "conversation_id": conversation_id, "message": question}

    proposal_id = _save_proposal(db, user_id, raw, "ACCEPTED", model.name)
    conversations.end(user_id, conversation_id)

    if proposal.action == "EXPLAIN":
        if not _has_permission(db, user_id, "EXPLAIN"):
            return {"kind": "blocked", "reasons": ["You have no active EXPLAIN permission."]}
        return {"kind": "explain", "message": model.explain(safe_text)}

    payee_id = None
    if proposal.action == "TRANSFER":
        if proposal.recipient not in payees:
            return rejected("UNKNOWN_PAYEE", proposal_id)
        payee_id = payees[proposal.recipient]["id"]
    try:
        txn_id, evaluation = prepare(
            db, user_id, proposal_id, action=proposal.action, asset=proposal.asset,
            source_asset=proposal.source_asset, payee_id=payee_id, amount_paise=to_paise(proposal.amount),
            ungrounded=find_ungrounded(db, words, proposal.model_dump()))
    except Refused as refusal:
        return rejected(refusal.code, proposal_id)
    transaction = show(db, user_id, txn_id)
    if evaluation["decision"] == "BLOCK":
        return {"kind": "blocked", "reasons": reasons(evaluation), "transaction": transaction}
    warnings = risks(transaction["details"], load_facts(db, user_id, transaction["details"], clock.now()), words)
    if warnings:
        audit.record(db, user_id, "RISKS_SHOWN", subject=txn_id, risks=[w["code"] for w in warnings])
    strange = unusual(transaction["details"], load_past(db, user_id, transaction["details"], clock.now()))
    return {"kind": "pending", "unusual": [s["message"] for s in strange], "risks": [w["message"] for w in warnings], "transaction": transaction,
            "assistant_note": proposal.reason, "warnings": execution_warnings(db, user_id, transaction["details"])}
