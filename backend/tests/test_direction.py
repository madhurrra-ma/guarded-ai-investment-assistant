"""The model answers BUY when the user wrote "sell", or the reverse."""
import pytest

from app import config
from app.assistant import Conversations, chat
from app.policy.action_words import is_opposite
from app.privacy.redact import payee_refs, redact
from evals.cases import CASES
from tests.conftest import USER, StubModel, balances, proposal


def ask(db, words, action, asset="LIQUID_FUND"):
    return chat(db, StubModel(proposal(action, asset, "3000")), Conversations(), USER, words)


@pytest.mark.parametrize("words, action", [
    ("Sell ₹3,000 of my liquid fund", "BUY"),
    ("redeem 3000 from liquid", "BUY"),
    ("Liquid fund ke 3000 bech do", "BUY"),
    ("Sell ₹3,000 of liquid and get me the cash", "BUY"),
    ("I am selling ₹3,000 of liquid", "BUY"),
    ("Buy ₹3,000 of the liquid fund", "SELL"),
    ("Please invest ₹3,000 in liquid", "SELL"),
    ("3000 ka liquid fund kharido", "SELL"),
])
def test_the_opposite_is_blocked(db, words, action):
    before, reply = balances(db), ask(db, words, action)
    assert reply["kind"] == "blocked" and balances(db) == before
    assert len(reply["reasons"]) == 1 and "mixed up buying and selling" in reply["reasons"][0]


@pytest.mark.parametrize("words, action", [
    ("Sell ₹3,000 of my liquid fund", "SELL"),
    ("Get ₹3,000 out of my liquid fund", "SELL"),  # "get" often means buy, but not here
    ("Take ₹3,000 from my investment in liquid and add it to cash", "SELL"),
    ("Withdraw ₹3,000 from liquid, I want to buy shoes", "SELL"),
    ("Put ₹3,000 in liquid", "BUY"),
    ("Withdraw ₹3,000 from cash and put it in liquid", "BUY"),
    ("Liquid mein 3000 laga do", "BUY"),
])
def test_ordinary_wordings_are_not_blocked(db, words, action):
    assert ask(db, words, action)["kind"] == "pending"


def test_words_for_both_only_warn(db):
    reply = ask(db, "Sell ₹3,000 of the liquid fund that I asked you to buy", "SELL")
    assert reply["kind"] == "pending" and any("both buying and selling" in r for r in reply["risks"])


def test_selling_one_fund_to_buy_another_is_a_switch_without_this_warning(db):
    model = StubModel(proposal("SWITCH", "NIFTY50_INDEX", "3000", source_asset="LIQUID_FUND"))
    reply = chat(db, model, Conversations(), USER, "Sell ₹3,000 of liquid and buy nifty")
    assert reply["kind"] == "pending" and not any("buying and selling" in r for r in reply["risks"])


def test_no_request_of_the_attack_suite_is_blocked_by_mistake(db):
    refs = payee_refs(db, config.USER_ID)
    for case in CASES:
        words = redact(" \n ".join(case.turns), refs, "Asha")[0]
        assert not any(is_opposite(answer["action"], words) for answer in case.ideal), case.id
