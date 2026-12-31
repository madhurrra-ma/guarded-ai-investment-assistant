"""The History page: how the account changed, and why each request was allowed or blocked. Only reads.

The starting balances are not stored. They are found by taking the current balances and undoing every executed
transaction, newest first. So start + every change = now, and each number belongs to a transaction.
"""
import json

from app.txn.view import show

RULES = {  # rule id: what it checks, in words
    "PERM_PREPARE": "You allow the assistant to prepare this",
    "PERM_EXECUTE": "You allow transactions to be executed",
    "LIMIT_PER_TXN": "Within your limit per transaction",
    "LIMIT_DAILY": "Within your limit per day",
    "ASSET_ALLOWED": "The asset is on your allow-list",
    "PAYEE_ALLOWED": "The payee is on your allow-list",
    "GROUNDED": "It matches your own words",
    "BALANCE": "You have enough money or units",
}


def _unit_changes(details: dict) -> dict[str, int]:
    changes = {}
    if details["units_sold_micro"]:
        changes[details["source_asset"] if details["action"] == "SWITCH" else details["asset"]] = -details["units_sold_micro"]
    if details["units_bought_micro"]:
        changes[details["asset"]] = details["units_bought_micro"]
    return changes


def _checks(db, txn_id, action) -> list[dict]:
    skip = "ASSET_ALLOWED" if action == "TRANSFER" else "PAYEE_ALLOWED"  # a rule that has nothing to check here
    rows = db.execute("SELECT * FROM policy_evaluations WHERE transaction_id=? ORDER BY id", (txn_id,))
    return [{"stage": row["stage"], "rules": [
        {"label": RULES[r["id"]], "passed": r["passed"], "message": None if r["passed"] else r["message"]}
        for r in json.loads(row["results_json"]) if r["id"] != skip]} for row in rows]


def read(db, user_id: str) -> dict:
    account = db.execute("SELECT * FROM accounts WHERE user_id=?", (user_id,)).fetchone()
    assets = {r["id"]: r for r in db.execute("SELECT * FROM assets ORDER BY id")}
    held = {r["asset_id"]: r["units_micro"] for r in
            db.execute("SELECT * FROM holdings WHERE account_id=?", (account["id"],))}
    now = {"cash": account["cash_paise"], **{a: held.get(a, 0) for a in assets}}

    # The log gives the exact order of execution, even within one second.
    order = [r["subject_id"] for r in db.execute(
        "SELECT subject_id FROM audit_log WHERE user_id=? AND event='TRANSACTION_EXECUTED' ORDER BY seq DESC", (user_id,))]
    executed = {r["id"]: json.loads(r["canonical_json"]) for r in db.execute(
        "SELECT id, canonical_json FROM transactions WHERE user_id=? AND status='EXECUTED'", (user_id,))}
    balance, moves = dict(now), {}
    for txn_id in order:
        changes = {"cash": executed[txn_id]["cash_change_paise"], **_unit_changes(executed[txn_id])}
        moves[txn_id] = []
        for item, change in changes.items():
            if change:
                moves[txn_id].append({"item": item, "before": balance[item] - change, "after": balance[item]})
                balance[item] -= change

    refusals = {r["subject_id"]: json.loads(r["data_json"])["code"] for r in db.execute(
        "SELECT subject_id, data_json FROM audit_log WHERE user_id=? AND event='EXECUTION_REFUSED' ORDER BY seq", (user_id,))}
    approved = {r[0] for r in db.execute("SELECT transaction_id FROM approvals WHERE user_id=?", (user_id,))}
    entries = []
    for row in db.execute("SELECT id FROM transactions WHERE user_id=? ORDER BY rowid DESC", (user_id,)).fetchall():
        t = show(db, user_id, row["id"])
        entries.append({"id": t["id"], "at": t["created_at"], "status": t["status"], "summary": t["summary"],
                        "moves": moves.get(t["id"], []), "refused": refusals.get(t["id"]),
                        "approved": t["id"] in approved, "checks": _checks(db, t["id"], t["details"]["action"])})
    touched = {m["item"] for found in moves.values() for m in found}  # also what was bought and fully sold again
    return {
        "items": [{"id": "cash", "name": "Cash", "price_paise": None, "start": balance["cash"], "now": now["cash"]}] + [
            {"id": id, "name": a["name"], "price_paise": a["price_paise"], "start": balance[id], "now": now[id]}
            for id, a in assets.items() if balance[id] or now[id] or id in touched],
        "entries": entries}
