import pytest

from app.money import rupees, to_paise, units
from app.txn import ledger
from app.txn.core import Refused
from tests.conftest import USER, balances


def run(db, action, asset, amount, source=None, payee=None):
    d = ledger.quote(db, action, asset, source, payee, amount)
    ledger.apply(db, USER, d)
    return d


def test_switch(db):
    run(db, "SWITCH", "NIFTY50_INDEX", 20_000_00, source="LIQUID_FUND")
    assert balances(db) == (1_00_000_00, {"LIQUID_FUND": 400_000_000, "NIFTY50_INDEX": 16_000_000, "INFY": 10_000_000})


def test_buy_sell_transfer(db):
    run(db, "BUY", "NIFTY50_INDEX", 5_000_00)
    run(db, "SELL", "LIQUID_FUND", 3_000_00)
    run(db, "TRANSFER", "INR", 500_00, payee="pay_1")
    assert balances(db) == (97_500_00, {"LIQUID_FUND": 485_000_000, "NIFTY50_INDEX": 4_000_000, "INFY": 10_000_000})


def test_equities_trade_in_whole_shares(db):
    d = run(db, "BUY", "INFY", 5_000_00)  # one share costs 1,500
    assert (d["units_bought_micro"], d["amount_paise"], d["requested_paise"]) == (3_000_000, 4_500_00, 5_000_00)


def test_switch_into_shares_keeps_the_change_as_cash(db):
    d = run(db, "SWITCH", "INFY", 5_000_00, source="LIQUID_FUND")
    assert d["cash_change_paise"] == 500_00


def test_selling_fund_units_rounds_against_the_seller(db):
    db.execute("UPDATE assets SET price_paise=30000 WHERE id='LIQUID_FUND'")
    d = ledger.quote(db, "SELL", "LIQUID_FUND", None, None, 100_00)
    assert d["units_sold_micro"] == 333_334


@pytest.mark.parametrize("args,code", [
    (("BUY", "INFY", None, None, 100_00), "AMOUNT_TOO_SMALL"),
    (("SELL", "INFY", None, None, 100_00), "AMOUNT_TOO_SMALL"),
    (("SWITCH", "INFY", "LIQUID_FUND", None, 100_00), "AMOUNT_TOO_SMALL"),
    (("BUY", "GOLD", None, None, 100_00), "UNKNOWN_ASSET"),
    (("SWITCH", "INFY", "INFY", None, 5_000_00), "SAME_ASSET"),
    (("HOLD", "INFY", None, None, 5_000_00), "UNKNOWN_ACTION")])
def test_refused_quotes(db, args, code):
    with pytest.raises(Refused, match=code):
        ledger.quote(db, *args)


def test_money_text():
    assert rupees(20_000_00) == "₹20,000" and rupees(1234567890) == "₹1,23,45,678.90" and rupees(50) == "₹0.50"
    assert to_paise("1.29") == 129 and units(16_000_000) == "16" and units(100) == "0.0001"
