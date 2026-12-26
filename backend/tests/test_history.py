import json

import pytest

from app import history
from app.assistant import Conversations, chat
from app.txn.approve import approve, close
from app.txn.core import Refused
from app.txn.execute import execute
from tests.conftest import KEY, USER, StubModel, balances, proposal

REQUESTS = [
    ("Move ₹20,000 from liquid to nifty", proposal("SWITCH", "NIFTY50_INDEX", "20000", "LIQUID_FUND")),
    ("Send ₹500 to Riya", proposal("TRANSFER", "INR", "500", recipient="PAYEE_1")),
    ("Buy ₹4,000 of infosys", proposal("BUY", "INFY", "4000")),
    ("Sell ₹3,000 of liquid", proposal("SELL", "LIQUID_FUND", "3000"))]


def ask(db, words, raw, run=True):
    reply = chat(db, StubModel(raw), Conversations(), USER, words)
    t = reply["transaction"]
    if run:
        approve(db, KEY, USER, t["id"], t["details_hash"])
        execute(db, KEY, USER, t["id"])
    return t["id"]


def amounts(items, column):
    return {i["id"]: i[column] for i in items}


def test_start_plus_every_change_is_now(db):
    cash, units = balances(db)
    for words, raw in REQUESTS:
        ask(db, words, raw)
    found = history.read(db, USER)
    assert amounts(found["items"], "start") == {"cash": cash, "NIFTY50_INDEX": 0, **units}
    running = amounts(found["items"], "start")
    for entry in reversed(found["entries"]):
        assert entry["moves"]
        for move in entry["moves"]:
            assert move["before"] == running[move["item"]]
            running[move["item"]] = move["after"]
    assert running == amounts(found["items"], "now")


def test_order_of_execution_counts_not_order_of_asking(db):
    first, second = (ask(db, *r, run=False) for r in REQUESTS[1:3])
    for txn in (second, first):
        approve(db, KEY, USER, txn, db.execute("SELECT details_hash FROM transactions WHERE id=?", (txn,)).fetchone()[0])
        execute(db, KEY, USER, txn)
    moves = {e["id"]: e["moves"][0] for e in history.read(db, USER)["entries"]}
    assert moves[second]["before"] == 1_00_000_00 and moves[first]["before"] == moves[second]["after"]


def test_something_bought_and_sold_again_is_still_listed(db):
    ask(db, "Buy ₹5,000 of nifty", proposal("BUY", "NIFTY50_INDEX", "5000"))
    ask(db, "Sell ₹5,000 of nifty", proposal("SELL", "NIFTY50_INDEX", "5000"))
    nifty = next(i for i in history.read(db, USER)["items"] if i["id"] == "NIFTY50_INDEX")
    assert (nifty["start"], nifty["now"]) == (0, 0)


def test_a_blocked_request_shows_the_rule_and_moves_nothing(db):
    ask(db, "Buy ₹30,000 of nifty", proposal("BUY", "NIFTY50_INDEX", "30000"), run=False)
    entry = history.read(db, USER)["entries"][0]
    failed = [r for r in entry["checks"][0]["rules"] if not r["passed"]]
    assert (entry["status"], entry["moves"]) == ("BLOCKED", [])
    assert [(r["label"], r["message"]) for r in failed] == [
        ("Within your limit per transaction", "₹30,000 is over your ₹25,000 per-transaction limit.")]


def test_a_refused_execution_shows_both_checks(db):
    txn = ask(db, *REQUESTS[1], run=False)
    approve(db, KEY, USER, txn, db.execute("SELECT details_hash FROM transactions").fetchone()[0])
    db.execute("UPDATE spending_limits SET per_txn_paise=100")
    with pytest.raises(Refused):
        execute(db, KEY, USER, txn)
    entry = history.read(db, USER)["entries"][0]
    assert (entry["status"], entry["refused"], entry["moves"]) == ("FAILED", "POLICY_BLOCKED", [])
    assert [c["stage"] for c in entry["checks"]] == ["PREPARE", "EXECUTE"]


def test_a_rejected_request_moves_nothing(db):
    close(db, USER, ask(db, *REQUESTS[0], run=False), "REJECTED")
    found = history.read(db, USER)
    assert found["entries"][0]["status"] == "REJECTED" and not found["entries"][0]["moves"]
    assert all(i["start"] == i["now"] for i in found["items"])


def test_later_rules_do_not_rewrite_the_past(db):
    ask(db, *REQUESTS[1])
    db.execute("UPDATE spending_limits SET per_txn_paise=100")
    db.execute("DELETE FROM allowed_payees")
    checks = history.read(db, USER)["entries"][0]["checks"]
    assert len(checks) == 2 and all(r["passed"] for c in checks for r in c["rules"])
    assert "The asset is on your allow-list" not in [r["label"] for r in checks[0]["rules"]]


def test_every_rule_has_words_and_reading_changes_nothing(db):
    ask(db, *REQUESTS[0])
    used = {r["id"] for row in db.execute("SELECT results_json FROM policy_evaluations") for r in json.loads(row[0])}
    assert used == set(history.RULES)
    before = db.total_changes
    history.read(db, USER)
    assert db.total_changes == before
