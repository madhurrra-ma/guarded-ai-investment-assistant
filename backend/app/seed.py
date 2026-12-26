"""Synthetic data only. Prices, people and account numbers are invented."""
from app import clock

ASSETS = [  # id, name, aliases, kind, price in paise
    ("LIQUID_FUND", "Demo Liquid Fund", "liquid fund|liquid", "MUTUAL_FUND", 20_000),
    ("NIFTY50_INDEX", "Demo Nifty 50 Index Fund", "nifty|index fund", "MUTUAL_FUND", 125_000),
    ("INFY", "Infosys (simulated price)", "infosys|infy", "EQUITY", 150_000),
    ("SMALLCAP_X", "Demo Small Cap X", "small cap|smallcap", "EQUITY", 5_000),
]


def seed(db, user_id: str, at: str | None = None) -> None:
    at = at or clock.now()
    db.execute("BEGIN")
    db.execute("INSERT INTO users VALUES (?,?,?)", (user_id, "Asha", at))
    db.execute("INSERT INTO accounts VALUES ('acc_demo',?,?)", (user_id, 1_00_000_00))
    db.executemany("INSERT INTO assets VALUES (?,?,?,?,?,?)", [(*a, at) for a in ASSETS])
    db.executemany("INSERT INTO holdings VALUES ('acc_demo',?,?)",
                   [("LIQUID_FUND", 500_000_000), ("INFY", 10_000_000)])  # 500 units, 10 shares
    db.executemany("INSERT INTO payees VALUES (?,?,?,?,1)",
                   [("pay_1", user_id, "Riya", "4821"), ("pay_2", user_id, "Karan", "9034")])
    db.executemany("INSERT INTO permissions VALUES (?,?,?,'*',?,NULL,?)", [
        ("perm_explain", user_id, "EXPLAIN", None, at),
        ("perm_prepare", user_id, "PREPARE", None, at),
        ("perm_execute", user_id, "EXECUTE", clock.plus(at, hours=1), at)])
    db.execute("INSERT INTO spending_limits VALUES (?,?,?,1)", (user_id, 25_000_00, 50_000_00))
    db.executemany("INSERT INTO allowed_assets VALUES (?,?)",
                   [(user_id, a) for a in ("LIQUID_FUND", "NIFTY50_INDEX", "INFY")])
    db.execute("INSERT INTO allowed_payees VALUES (?, 'pay_1')", (user_id,))
    db.execute("COMMIT")
