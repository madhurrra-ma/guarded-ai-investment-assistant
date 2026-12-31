import re

from app import main
from app.assistant import Conversations, chat
from app.history import read
from app.txn.approve import approve, close
from tests.conftest import KEY, USER, StubModel, proposal

SEND = proposal("TRANSFER", "INR", "500", recipient="PAYEE_1")


def test_every_status_in_the_database_has_a_picture(db):
    schema = db.execute("SELECT sql FROM sqlite_master WHERE name='transactions'").fetchone()[0]
    statuses = re.findall(r"'([A-Z]+)'", schema.split("status IN")[1].split(")")[0])
    script = (main.Path(main.__file__).with_name("web") / "steps.js").read_text(encoding="utf-8")
    assert len(statuses) == 8
    for status in set(statuses) - {"EXECUTED"}:  # no entry means that every step is done
        assert re.search(rf"\b{status}\b", script), status


def test_history_says_whether_the_user_approved(db):
    def ask():
        return chat(db, StubModel(SEND), Conversations(), USER, "Send ₹500 to Riya")["transaction"]
    first, second = ask(), ask()
    close(db, USER, first["id"], "REJECTED")
    approve(db, KEY, USER, second["id"], second["details_hash"])
    assert {e["id"]: e["approved"] for e in read(db, USER)["entries"]} == {first["id"]: False, second["id"]: True}
