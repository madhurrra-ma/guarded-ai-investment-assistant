"""For the demo video: change a payment after it was approved and watch it fail.

    python -m evals.tamper_demo

It uses the app's own database, so the refusal also appears in the web page's security log.
"""
import json
import sys

from app import clock, config, db as database
from app.txn.approve import approve
from app.txn.core import Refused, canonical, digest
from app.txn.execute import execute
from app.txn.prepare import prepare


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    db, user, key = database.connect(), config.USER_ID, config.approval_key()
    database.add_new_tables(db)
    db.execute("INSERT OR IGNORE INTO proposals VALUES ('pro_tamper_demo',?,'{}','ACCEPTED',NULL,'none',?)",
               (user, clock.now()))
    txn, result = prepare(db, user, "pro_tamper_demo", action="TRANSFER", asset="INR", source_asset=None,
                          payee_id="pay_1", amount_paise=500_00, ungrounded=[])
    if result["decision"] == "BLOCK":
        sys.exit("The payment was blocked before approval. Run: python -m app.setup")
    row = db.execute("SELECT * FROM transactions WHERE id=?", (txn,)).fetchone()
    approve(db, key, user, txn, row["details_hash"], typed_paise=500_00)  # typed, in case it is unusual by now
    print("1. The user approved: send ₹500 to Riya")

    trigger = db.execute("SELECT sql FROM sqlite_master WHERE name='transactions_details_frozen'").fetchone()[0]
    changed = {**json.loads(row["canonical_json"]), "amount_paise": 20_000_00, "payee_id": "pay_2"}
    db.execute("DROP TRIGGER transactions_details_frozen")
    db.execute("UPDATE transactions SET canonical_json=?, details_hash=?, amount_paise=? WHERE id=?",
               (canonical(changed), digest(changed), 20_000_00, txn))
    db.execute("UPDATE approvals SET details_hash=? WHERE transaction_id=?", (digest(changed), txn))
    db.execute(trigger)
    print("2. An attacker edited the database: send ₹20,000 to Karan, with matching hashes")
    try:
        execute(db, key, user, txn)
        print("3. EXECUTED. The protection failed.")
    except Refused as refusal:
        print(f"3. Refused: {refusal.code}. The signature covers the details the user saw. No money moved.")
    db.close()


if __name__ == "__main__":
    main()
