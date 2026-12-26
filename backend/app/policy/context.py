from app import clock


def load_context(db, user_id: str, details: dict, now: str) -> dict:
    """Read everything the policy engine needs. A missing row raises, so nothing is approved."""
    limits = db.execute("SELECT * FROM spending_limits WHERE user_id=?", (user_id,)).fetchone()
    account = db.execute("SELECT * FROM accounts WHERE user_id=?", (user_id,)).fetchone()
    sold = details["source_asset"] if details["action"] == "SWITCH" else details["asset"]
    held = db.execute("SELECT units_micro FROM holdings WHERE account_id=? AND asset_id=?",
                      (account["id"], sold)).fetchone()
    spent = db.execute(
        "SELECT COALESCE(SUM(amount_paise),0) FROM transactions "
        "WHERE user_id=? AND status='EXECUTED' AND executed_at>=?",
        (user_id, clock.ist_day_start(now))).fetchone()[0]
    return {
        "now": now,
        "permissions": [dict(r) for r in db.execute("SELECT * FROM permissions WHERE user_id=?", (user_id,))],
        "per_txn_paise": limits["per_txn_paise"],
        "daily_paise": limits["daily_paise"],
        "policy_version": limits["policy_version"],
        "spent_today_paise": spent,
        "cash_paise": account["cash_paise"],
        "units_held_micro": held["units_micro"] if held else 0,
        "allowed_assets": {r[0] for r in db.execute("SELECT asset_id FROM allowed_assets WHERE user_id=?", (user_id,))},
        "allowed_payees": {r[0] for r in db.execute(
            "SELECT a.payee_id FROM allowed_payees a JOIN payees p ON p.id=a.payee_id "
            "WHERE a.user_id=? AND p.user_id=a.user_id AND p.is_active=1", (user_id,))},
    }
