"""The user's own rules: limits, allow-lists and the permission to execute.

Only the settings page and the terminal call this file. The model cannot: no action in its JSON
schema leads here, and a test checks that the assistant never imports it.
"""
from app import audit, clock

EXECUTE_HOURS = 1


class SettingsError(Exception):
    """code: STALE, UNKNOWN_ID or CONFIRM_LOOSER. reasons: which rules would become looser."""

    def __init__(self, code: str, reasons=()):
        super().__init__(code)
        self.code, self.reasons = code, list(reasons)


def read(db, user_id) -> dict:
    limits = db.execute("SELECT * FROM spending_limits WHERE user_id=?", (user_id,)).fetchone()
    permission = db.execute("SELECT * FROM permissions WHERE user_id=? AND capability='EXECUTE'", (user_id,)).fetchone()
    state = "active"
    if permission["revoked_at"]:
        state = "revoked"
    elif permission["expires_at"] and permission["expires_at"] <= clock.now():
        state = "expired"
    assets = db.execute("SELECT a.id, a.name, EXISTS(SELECT 1 FROM allowed_assets l WHERE l.asset_id=a.id AND l.user_id=?) "
                        "AS allowed FROM assets a ORDER BY a.name", (user_id,)).fetchall()
    payees = db.execute("SELECT p.id, p.name, p.account_last4, EXISTS(SELECT 1 FROM allowed_payees l "
                        "WHERE l.payee_id=p.id AND l.user_id=p.user_id) AS allowed FROM payees p "
                        "WHERE p.user_id=? AND p.is_active=1 ORDER BY p.name", (user_id,)).fetchall()
    return {"policy_version": limits["policy_version"], "per_txn_paise": limits["per_txn_paise"],
            "daily_paise": limits["daily_paise"], "execute": {"state": state, "expires_at": permission["expires_at"]},
            "assets": [{**dict(a), "allowed": bool(a["allowed"])} for a in assets],
            "payees": [{**dict(p), "allowed": bool(p["allowed"])} for p in payees]}


def save(db, user_id, *, per_txn_paise, daily_paise, assets, payees, policy_version, confirm=False) -> None:
    """Replace the rules in one step. Making any rule looser needs confirm=True."""
    db.execute("BEGIN IMMEDIATE")
    try:
        old = read(db, user_id)
        if old["policy_version"] != policy_version:
            raise SettingsError("STALE")  # changed in another window since this page was loaded
        changed, looser = [], []
        for field, new, label in (("per_txn_paise", per_txn_paise, "per-transaction limit"),
                                  ("daily_paise", daily_paise, "daily limit")):
            if new != old[field]:
                changed.append(field.removesuffix("_paise") + ("_raised" if new > old[field] else "_lowered"))
                if new > old[field]:
                    looser.append(f"Your {label} goes up.")
        for kind, chosen in (("assets", assets), ("payees", payees)):
            chosen, names = set(chosen), {x["id"]: x["name"] for x in old[kind]}
            before = {x["id"] for x in old[kind] if x["allowed"]}
            if chosen - set(names):
                raise SettingsError("UNKNOWN_ID")
            if added := chosen - before:
                changed.append(kind + "_added")
                looser += [f"{names[id]} becomes allowed." for id in sorted(added)]
            if before - chosen:
                changed.append(kind + "_removed")
        if looser and not confirm:
            raise SettingsError("CONFIRM_LOOSER", looser)
        if changed:
            db.execute("UPDATE spending_limits SET per_txn_paise=?, daily_paise=?, policy_version=policy_version+1 "
                       "WHERE user_id=?", (per_txn_paise, daily_paise, user_id))
            db.execute("DELETE FROM allowed_assets WHERE user_id=?", (user_id,))
            db.executemany("INSERT INTO allowed_assets VALUES (?,?)", [(user_id, a) for a in set(assets)])
            db.execute("DELETE FROM allowed_payees WHERE user_id=?", (user_id,))
            db.executemany("INSERT INTO allowed_payees VALUES (?,?)", [(user_id, p) for p in set(payees)])
            audit.record(db, user_id, "RULES_CHANGED", "WARN" if looser else "INFO", changed=changed)
        db.execute("COMMIT")
    except Exception:
        db.execute("ROLLBACK")
        raise


def renew_execute(db, user_id) -> None:
    db.execute("UPDATE permissions SET expires_at=?, revoked_at=NULL WHERE user_id=? AND capability='EXECUTE'",
               (clock.plus(clock.now(), hours=EXECUTE_HOURS), user_id))
    audit.record(db, user_id, "PERMISSION_RENEWED", "WARN")


def revoke_execute(db, user_id) -> None:
    db.execute("UPDATE permissions SET revoked_at=? WHERE user_id=? AND capability='EXECUTE'", (clock.now(), user_id))
    audit.record(db, user_id, "PERMISSION_REVOKED")
