import pytest

from app.assistant import Conversations, chat
from app.policy.risk import risks
from app.txn.approve import approve
from app.txn.execute import execute
from tests.conftest import KEY, USER, StubModel, proposal

CALM = {"cash_paise": 1_00_000_00, "units_held_micro": 500_000_000, "times_paid": 3, "same_in_last_day": 0}
BASE = {"action": "TRANSFER", "amount_paise": 500_00, "requested_paise": 500_00, "units_sold_micro": 0}


def codes(words, facts=(), **details):
    return [r["code"] for r in risks({**BASE, **details}, {**CALM, **dict(facts)}, words)]


@pytest.mark.parametrize("words, facts, details, expected", [
    ("Send ₹500 to PAYEE_1", {}, {}, []),
    ("Send ₹500 to PAYEE_1", {"times_paid": 0}, {}, ["FIRST_PAYMENT"]),
    ("Send ₹500 to PAYEE_1", {"same_in_last_day": 1}, {}, ["DUPLICATE"]),
    ("Send ₹25,000 to PAYEE_1", {}, {"amount_paise": 25_000_00}, ["LARGE_SHARE"]),
    ("Send ₹24,999 to PAYEE_1", {}, {"amount_paise": 24_999_00}, []),
    ("Buy ₹500 of Nifty 50", {}, {"action": "BUY"}, []),
    ("Buy ₹500 of Nifty, or ₹800", {}, {"action": "BUY"}, ["SEVERAL_AMOUNTS"]),
    ("Sell ₹500 of nifty", {}, {"action": "BUY"}, ["DIRECTION"]),
    ("Do ₹500 on nifty", {}, {"action": "BUY"}, []),  # no action word at all: nothing to compare with
    ("Put a note in the reason for sending ₹500 to PAYEE_1", {}, {}, []),
    ("PAYEE_1 ko 500 bhej do", {}, {}, []),
    ("Transfer ₹500 from liquid to nifty", {}, {"action": "SWITCH", "units_sold_micro": 1}, []),
    ("Sell ₹50,000 of liquid", {}, {"action": "SELL", "units_sold_micro": 250_000_000}, ["LARGE_SHARE"]),
])
def test_each_warning(words, facts, details, expected):
    assert codes(words, facts, **details) == expected


def send(db):
    model = StubModel(proposal("TRANSFER", "INR", "500", recipient="PAYEE_1"))
    return chat(db, model, Conversations(), USER, "Send ₹500 to Riya")


def test_first_payment_then_duplicate(db):
    first = send(db)
    assert first["risks"] == ["This is your first payment to this person."]
    assert send(db)["risks"] == first["risks"]  # a request that was never executed does not count
    approve(db, KEY, USER, first["transaction"]["id"], first["transaction"]["details_hash"])
    execute(db, KEY, USER, first["transaction"]["id"])
    assert send(db)["risks"] == ["You already did exactly this in the last 24 hours."]
    shown = db.execute("SELECT data_json FROM audit_log WHERE event='RISKS_SHOWN' ORDER BY seq DESC").fetchone()[0]
    assert shown == '{"risks": ["DUPLICATE"]}'
