import pytest

from app import clock
from app.money import typed_paise
from app.policy.unusual import unusual
from app.txn.approve import approve
from app.txn.core import Refused
from tests.conftest import KEY, USER, balances, proposal
from tests.test_api import ask as ask_web, client  # noqa: F401
from tests.test_history import ask

CALM = {"amounts": [500_00] * 5, "recent": 0, "rules_just_loosened": False}


def pay(db, rupees, run=True):
    return ask(db, f"Send ₹{rupees} to Riya", proposal("TRANSFER", "INR", str(rupees), recipient="PAYEE_1"), run)


def row(db, txn):
    return db.execute("SELECT * FROM transactions WHERE id=?", (txn,)).fetchone()


def an_hour_later(monkeypatch):
    later = clock.plus(clock.now(), minutes=45)  # past the burst, but executing is still permitted
    monkeypatch.setattr(clock, "now", lambda: later)


@pytest.mark.parametrize("amount, past, expected", [
    (500_00, {}, []), (1_500_00, {}, []), (1_500_01, {}, ["FAR_ABOVE_USUAL"]),
    (9_000_00, {"amounts": [500_00] * 4}, []),  # too little history to call anything unusual
    (9_000_00, {"amounts": [500_00] * 5 + [20_000_00]}, ["FAR_ABOVE_USUAL"]),  # one large payment does not make it normal
    (500_00, {"recent": 4}, []), (500_00, {"recent": 5}, ["MANY_AT_ONCE"]),
    (500_00, {"rules_just_loosened": True}, ["RULES_JUST_LOOSENED"])])
def test_each_reason(amount, past, expected):
    assert [u["code"] for u in unusual({"amount_paise": amount}, {**CALM, **past})] == expected


def test_a_far_larger_payment_needs_the_typed_amount(db, monkeypatch):
    for _ in range(5):
        pay(db, 100)
    an_hour_later(monkeypatch)
    pay(db, 200)  # ordinary: no extra step
    txn = pay(db, 5000, run=False)
    before, stored = balances(db), row(db, txn)["details_hash"]
    for typed in (None, 500_00, 0):
        with pytest.raises(Refused) as refused:
            approve(db, KEY, USER, txn, stored, typed_paise=typed)
        assert refused.value.code == "CONFIRM_UNUSUAL" and "₹100" in refused.value.reasons[0]
        assert row(db, txn)["status"] == "PENDING"
    assert balances(db) == before
    approve(db, KEY, USER, txn, stored, typed_paise=5000_00)
    assert row(db, txn)["status"] == "APPROVED"
    event = db.execute("SELECT data_json FROM audit_log WHERE event='UNUSUAL_CONFIRMED'").fetchone()[0]
    assert event == '{"risks": ["FAR_ABOVE_USUAL"]}'


def test_requests_that_never_ran_do_not_change_what_is_usual(db, monkeypatch):
    for _ in range(5):
        pay(db, 100)
    for _ in range(9):
        pay(db, 9000, run=False)
    an_hour_later(monkeypatch)
    txn = pay(db, 9000, run=False)
    with pytest.raises(Refused, match="CONFIRM_UNUSUAL"):
        approve(db, KEY, USER, txn, row(db, txn)["details_hash"])


def test_other_kinds_of_transaction_do_not_count(db, monkeypatch):
    for _ in range(5):
        pay(db, 100)
    an_hour_later(monkeypatch)
    ask(db, "Buy ₹5,000 of nifty", proposal("BUY", "NIFTY50_INDEX", "5000"))  # would raise if it were unusual


def test_history_is_read_again_when_approving(db):
    waiting = pay(db, 100, run=False)  # nothing strange yet
    for _ in range(5):
        pay(db, 100)
    with pytest.raises(Refused) as refused:
        approve(db, KEY, USER, waiting, row(db, waiting)["details_hash"])
    assert refused.value.reasons == ["You executed 5 transactions in the last 10 minutes."]


def test_loosening_a_rule_makes_the_next_payment_need_more(client):  # noqa: F811
    rules = {"per_txn_rupees": 25_000, "daily_rupees": 90_000, "assets": ["LIQUID_FUND", "NIFTY50_INDEX", "INFY"],
             "payees": ["pay_1"], "policy_version": 1, "confirm": True}
    assert client.post("/api/settings", json=rules).status_code == 200
    reply = ask_web(client)
    txn = reply["transaction"]
    url, body = f"/api/transactions/{txn['id']}/approve", {"details_hash": txn["details_hash"]}
    assert "made looser" in reply["unusual"][0]
    refused = client.post(url, json=body)
    assert refused.status_code == 409 and refused.json()["detail"] == {"code": "CONFIRM_UNUSUAL", "reasons": reply["unusual"]}
    assert client.post(url, json={**body, "typed_amount": "₹ 500"}).json()["status"] == "EXECUTED"


@pytest.mark.parametrize("text, paise", [
    ("5000", 5000_00), ("₹5,000", 5000_00), (" 99.50 ", 99_50), ("99.505", None), ("", None), (None, None),
    ("five", None), ("NaN", None), ("Infinity", None), ("1e999999999", None)])
def test_typed_amounts(text, paise):
    assert typed_paise(text) == paise
