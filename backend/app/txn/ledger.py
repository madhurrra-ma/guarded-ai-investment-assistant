"""The paper-trading engine: price a request, then apply it. Whole paise and millionths of a unit."""
from app.txn.core import Refused

MICRO = 1_000_000


def _asset(db, asset_id):
    row = db.execute("SELECT * FROM assets WHERE id=?", (asset_id,)).fetchone()
    if row is None:
        raise Refused("UNKNOWN_ASSET")
    return row


def _buy(asset, paise):
    """Most units that fit in the money. Equities trade in whole shares."""
    units = paise * MICRO // asset["price_paise"]
    if asset["kind"] == "EQUITY":
        units -= units % MICRO
        return units, units // MICRO * asset["price_paise"]
    return units, paise


def _sell(asset, paise):
    """Units to give up for the money. Fund units round up, so we never pay for units not sold."""
    if asset["kind"] == "EQUITY":
        shares = paise // asset["price_paise"]
        return shares * MICRO, shares * asset["price_paise"]
    return -(-paise * MICRO // asset["price_paise"]), paise


def quote(db, action, asset, source_asset, payee_id, amount_paise, ungrounded=()) -> dict:
    """Turn a request into the exact details the user will approve."""
    source_asset = source_asset if action == "SWITCH" else None
    d = {"action": action, "asset": asset, "source_asset": source_asset, "payee_id": payee_id,
         "requested_paise": amount_paise, "amount_paise": amount_paise,
         "units_sold_micro": 0, "units_bought_micro": 0,
         "asset_price_paise": None, "source_price_paise": None, "cash_change_paise": 0,
         "ungrounded": list(ungrounded)}
    if action == "TRANSFER":
        d["cash_change_paise"] = -amount_paise
        return d
    target = _asset(db, asset)
    d["asset_price_paise"] = target["price_paise"]
    if action == "BUY":
        d["units_bought_micro"], d["amount_paise"] = _buy(target, amount_paise)
        d["cash_change_paise"] = -d["amount_paise"]
    elif action == "SELL":
        d["units_sold_micro"], d["amount_paise"] = _sell(target, amount_paise)
        d["cash_change_paise"] = d["amount_paise"]
    elif action == "SWITCH":
        if asset == source_asset:
            raise Refused("SAME_ASSET")
        source = _asset(db, source_asset)
        d["source_price_paise"] = source["price_paise"]
        d["units_sold_micro"], d["amount_paise"] = _sell(source, amount_paise)
        d["units_bought_micro"], cost = _buy(target, d["amount_paise"])
        d["cash_change_paise"] = d["amount_paise"] - cost  # left over from whole shares
        if not d["units_bought_micro"]:
            raise Refused("AMOUNT_TOO_SMALL")
    else:
        raise Refused("UNKNOWN_ACTION")
    if d["amount_paise"] <= 0 or not (d["units_sold_micro"] or d["units_bought_micro"]):
        raise Refused("AMOUNT_TOO_SMALL")
    return d


def check_prices(db, d: dict) -> None:
    """The approved price must still be the current price."""
    for asset, price in ((d["asset"], d["asset_price_paise"]), (d["source_asset"], d["source_price_paise"])):
        if price is not None and _asset(db, asset)["price_paise"] != price:
            raise Refused("PRICE_CHANGED")


def _move_units(db, account_id, asset, change):
    db.execute("INSERT OR IGNORE INTO holdings VALUES (?,?,0)", (account_id, asset))
    db.execute("UPDATE holdings SET units_micro=units_micro+? WHERE account_id=? AND asset_id=?",
               (change, account_id, asset))


def apply(db, user_id: str, d: dict) -> None:
    """Must run inside a database transaction. The tables refuse balances below zero."""
    account = db.execute("SELECT id FROM accounts WHERE user_id=?", (user_id,)).fetchone()["id"]
    if d["units_sold_micro"]:
        sold = d["source_asset"] if d["action"] == "SWITCH" else d["asset"]
        _move_units(db, account, sold, -d["units_sold_micro"])
    if d["units_bought_micro"]:
        _move_units(db, account, d["asset"], d["units_bought_micro"])
    db.execute("UPDATE accounts SET cash_paise=cash_paise+? WHERE id=?", (d["cash_change_paise"], account))
