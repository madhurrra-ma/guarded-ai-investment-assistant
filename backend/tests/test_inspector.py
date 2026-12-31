"""The page must show exactly what the model got, not something that only looks like it."""
import json

import pytest

from app.assistant import Conversations, chat
from app.reader import read_document
from tests.conftest import USER, StubModel, proposal

SEND = proposal("TRANSFER", "INR", "500", recipient="PAYEE_1")


@pytest.mark.parametrize("answer, kind", [
    (SEND, "pending"), (proposal("BUY", "INFY", "90000"), "blocked"), ("not JSON", "rejected"),
    (proposal("CLARIFY", missing=["amount"]), "clarify"), (proposal("EXPLAIN"), "explain")])
def test_every_kind_of_reply_shows_what_the_model_got(db, answer, kind):
    model = StubModel(answer)
    reply = chat(db, model, Conversations(), USER, "My PAN is ABCDE1234F. Send ₹500 to Riya")
    assert reply["kind"] == kind
    assert reply["ai_received"] == "My PAN is [PAN]. Send ₹500 to PAYEE_1"
    assert json.loads(model.seen[0])[-1]["content"] == reply["ai_received"]


def test_the_document_reader_too(db):
    model = StubModel()
    reply = read_document(db, model, USER, "Pay Riya, phone 9876543210")
    assert reply["ai_received"] == model.seen[0] == "Pay PAYEE_1, phone [PHONE]"


def test_the_original_text_is_not_stored(db):
    chat(db, StubModel(SEND), Conversations(), USER, "My PAN is ABCDE1234F. Send ₹500 to Riya")
    tables = [r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")]
    stored = " ".join(str(tuple(row)) for t in tables for row in db.execute(f"SELECT * FROM {t}"))
    assert "ABCDE1234F" not in stored and "My PAN" not in stored
