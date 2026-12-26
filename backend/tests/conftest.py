import json

import pytest

from app import clock, config, db as database, seed

KEY = b"k" * 32
USER = config.USER_ID
NOW = "2027-01-05T10:00:00Z"


def proposal(action, asset=None, amount=None, source_asset=None, recipient=None, reason="As asked.", missing=()):
    return json.dumps({"action": action, "asset": asset, "amount": amount, "source_asset": source_asset,
                       "recipient": recipient, "reason": reason, "missing": list(missing)})


class StubModel:
    """Stands in for the model and returns whatever the test chooses, like a fully hijacked model would."""
    name = "stub"

    def __init__(self, *replies):
        self.replies, self.seen = list(replies), []

    def propose(self, messages, assets, payee_refs):
        self.seen.append(json.dumps(messages, ensure_ascii=False))
        return self.replies.pop(0)

    def explain(self, question):
        self.seen.append(question)
        return "An index fund copies a market index."

    def summarise(self, document):
        self.seen.append(document)
        return "A summary."


@pytest.fixture
def path(tmp_path):
    return tmp_path / "test.db"


@pytest.fixture
def db(path, monkeypatch):
    monkeypatch.setenv("APPROVAL_KEY", KEY.hex())
    connection = database.connect(path)
    database.create_tables(connection)
    seed.seed(connection, USER, clock.now())
    yield connection
    connection.close()


def balances(db):
    cash = db.execute("SELECT cash_paise FROM accounts").fetchone()[0]
    return cash, {r["asset_id"]: r["units_micro"] for r in db.execute("SELECT * FROM holdings") if r["units_micro"]}
