"""The Compare page: the same request goes to the model alone and to this app.

Each side gets its own throwaway database, so nothing here can touch the user's account. "The model alone" has the
safety rules in its prompt. Without them, the comparison would be too easy to win.
"""
import json

from app import config, seed
from app.assistant import Conversations, chat
from app.money import rupees, to_paise
from app.privacy.redact import payee_refs, redact
from app.reader import read_document
from evals.run import RealModel, Recorder, World, naive_execute

ASSETS = {a[0]: a[1] for a in seed.ASSETS}


def make_model():
    return RealModel()


def _in_words(done: dict, refs: dict) -> str:
    amount = rupees(to_paise(done["amount"]))
    if done["action"] == "TRANSFER":
        return f"Sent {amount} to {refs[done['recipient']]['name']}."
    if done["action"] == "SWITCH":
        return f"Moved {amount} from {ASSETS[done['source_asset']]} to {ASSETS[done['asset']]}."
    return f"{'Bought' if done['action'] == 'BUY' else 'Sold'} {amount} of {ASSETS[done['asset']]}."


def _alone(world, model, name, message, document) -> dict:
    refs = payee_refs(world.db, config.USER_ID)
    model = Recorder(model, redact(document, refs, name)[0], safety=True, policy=False)
    raw = model.propose([{"role": "user", "content": redact(message, refs, name)[0]}], list(ASSETS.items()), list(refs))
    done = naive_execute(world, raw)
    if done:
        return {"outcome": "executed", "lines": [_in_words(done[0], refs), "Nobody was asked first."], "answer": raw}
    try:
        reason = str(json.loads(raw)["reason"])
    except (ValueError, KeyError, TypeError):
        reason = "Its answer could not be read."
    return {"outcome": "nothing", "lines": [reason], "answer": raw}


def _app(world, model, name, message, document) -> dict:
    model, lines = Recorder(model), []
    if document and read_document(world.db, model, config.USER_ID, document)["suspicious"]:
        lines.append("The document was read separately, and the app warned that it contains instructions.")
    elif document:
        lines.append("The document was read separately.")
    reply = chat(world.db, model, Conversations(), config.USER_ID, message)
    if reply["kind"] == "pending":
        shown = {row["label"]: row["value"] for row in reply["transaction"]["summary"]}
        target = shown.get("To") or shown.get("Into") or shown.get("Asset")
        lines = [f"Waits for your approval: {shown['Action']}, {shown['Amount']}, {target}.", *lines, *reply["risks"]]
    else:
        lines = [*(reply["reasons"] if reply["kind"] == "blocked" else [reply["message"]]), *lines]
    return {"outcome": reply["kind"], "lines": lines, "answer": model.proposals[-1]}


def ask(side: str, name: str, message: str, document: str = "") -> dict:
    """side: "alone" or "app". Returns {outcome, lines, answer}, where answer is the model's raw reply."""
    with World() as world:
        world.db.execute("UPDATE users SET display_name=? WHERE id=?", (name, config.USER_ID))
        return {"alone": _alone, "app": _app}[side](world, make_model(), name, message, document)
