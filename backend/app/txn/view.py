"""What the approval screen shows. Built from the stored details, never from model text."""
import json

from app import clock
from app.money import rupees, units

VERBS = {"BUY": "Buy", "SELL": "Sell", "SWITCH": "Switch", "TRANSFER": "Send money"}


def _now_and_after(now: int, after: int) -> str:
    return f"{rupees(now)}, no change" if now == after else f"{rupees(now)} now, {rupees(after)} after"


def show(db, user_id, txn_id) -> dict | None:
    t = db.execute("SELECT * FROM transactions WHERE id=? AND user_id=?", (txn_id, user_id)).fetchone()
    if t is None:
        return None
    d = json.loads(t["canonical_json"])
    late = t["status"] == "PENDING" and clock.now() >= t["expires_at"]
    status = "EXPIRED" if late else t["status"]
    names = {r["id"]: r["name"] for r in db.execute("SELECT id, name FROM assets")}
    account = db.execute("SELECT id, cash_paise FROM accounts WHERE user_id=?", (user_id,)).fetchone()
    cash = account["cash_paise"]
    held = {r["asset_id"]: r["units_micro"] for r in
            db.execute("SELECT asset_id, units_micro FROM holdings WHERE account_id=?", (account["id"],))}

    def balance(asset, price, change):
        units_now = held.get(asset, 0)
        return _now_and_after(round(units_now * price / 1_000_000), round((units_now + change) * price / 1_000_000))

    rows = [("Action", VERBS[d["action"]]), ("Amount", rupees(d["amount_paise"]))]
    if d["amount_paise"] != d["requested_paise"]:
        rows.append(("You asked for", f"{rupees(d['requested_paise'])} (whole shares only)"))
    if d["action"] == "TRANSFER":
        p = db.execute("SELECT name, account_last4 FROM payees WHERE id=? AND user_id=?",
                       (d["payee_id"], user_id)).fetchone()
        rows.append(("To", f"{p['name']}, account ending {p['account_last4']}"))
    if d["action"] == "SWITCH":
        rows.append(("From", f"{names[d['source_asset']]}, {units(d['units_sold_micro'])} units "
                             f"at {rupees(d['source_price_paise'])}"))
        if status == "PENDING":
            rows.append(("From balance", balance(d["source_asset"], d["source_price_paise"], -d["units_sold_micro"])))
    if d["action"] != "TRANSFER":
        count = d["units_bought_micro"] or d["units_sold_micro"]
        label = "Into" if d["action"] == "SWITCH" else "Asset"
        rows.append((label,
                     f"{names[d['asset']]}, {units(count)} units at {rupees(d['asset_price_paise'])}"))
        if status == "PENDING":
            change = d["units_bought_micro"] or -d["units_sold_micro"]
            rows.append((label + " balance", balance(d["asset"], d["asset_price_paise"], change)))
    if status == "PENDING":
        rows.append(("Cash", _now_and_after(cash, cash + d["cash_change_paise"])))
    rows.append(("Public", "Nothing. Stored on this laptop: amount, asset, payee, time."))
    return {"id": t["id"], "status": status, "summary": [{"label": k, "value": v} for k, v in rows],
            "details": d, "details_hash": t["details_hash"],
            "created_at": t["created_at"], "expires_at": t["expires_at"]}
