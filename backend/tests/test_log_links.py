import threading

import pytest

from app import audit, config, db as database
from evals.log_demo import EDITS, attack
from tests.conftest import KEY, USER
from tests.test_api import client  # noqa: F401

EXPECTED = {
    "Nothing": (None, None), "Changes entry 2": ("CHANGED", 2), "Removes entry 2": ("REMOVED", 2),
    "Removes entry 2 and closes the gap": ("CHANGED", 2), "Swaps entries 1 and 2": ("CHANGED", 1),
    "Adds an entry": ("CHANGED", 5), "Removes the newest entry": ("END_REMOVED", 4),
}


@pytest.fixture
def log(db):
    for event in ("ONE", "TWO", "THREE", "FOUR"):
        audit.record(db, USER, event)
    return db


def found(db):
    result = audit.check(db)
    return result["problem"], result["seq"]


@pytest.mark.parametrize("name,sql", EDITS)
def test_every_edit_is_noticed(log, name, sql):
    attack(log, sql)
    assert found(log) == EXPECTED[name]


@pytest.mark.parametrize("name,sql", EDITS[1:])
def test_an_edit_stays_visible_when_the_app_keeps_writing(log, name, sql):
    attack(log, sql)
    for _ in range(3):
        audit.record(log, USER, "LATER")
    database.add_new_tables(log)  # what a restart does
    assert found(log)[0]


@pytest.mark.parametrize("column,value", [
    ("at", "2020-01-01T00:00:00Z"), ("user_id", None), ("event", "x"), ("severity", "ALERT"),
    ("subject_id", "txn_9"), ("data_json", '{"code": "x"}')])
def test_every_column_is_covered(log, column, value):
    log.execute("DROP TRIGGER audit_no_update")
    log.execute(f"UPDATE audit_log SET {column}=? WHERE seq=3", (value,))
    assert found(log) == ("CHANGED", 3)


def test_removing_the_newest_entries_and_moving_the_end_back_is_noticed(log):
    link = log.execute("SELECT link FROM audit_links WHERE seq=2").fetchone()[0]
    attack(log, f"""DELETE FROM audit_log WHERE seq>2; DELETE FROM audit_links WHERE seq>2;
        UPDATE sqlite_sequence SET seq=2 WHERE name='audit_log'; UPDATE audit_end SET seq=2, link='{link}'""")
    assert found(log) == ("END_REMOVED", 3)
    audit.record(log, USER, "LATER")  # must not sign the edited end as if it were real
    assert found(log) == ("CHANGED", 3)


def test_new_links_cannot_be_made_without_the_key(log, monkeypatch):
    monkeypatch.setenv("APPROVAL_KEY", "ee" * 32)
    attack(log, "UPDATE audit_log SET event='x' WHERE seq=2; DELETE FROM audit_links; DELETE FROM audit_end")
    audit.start_links(log)
    assert found(log) == (None, None)  # it looks fine with the attacker's own key
    monkeypatch.setenv("APPROVAL_KEY", KEY.hex())
    assert found(log) == ("CHANGED", 1)


def test_a_log_from_an_older_version_is_linked_once(log):
    log.executescript("DROP TABLE audit_links; DROP TABLE audit_end")
    database.add_new_tables(log)
    result = audit.check(log)
    assert (result["problem"], result["entries"], result["older"]) == (None, 4, 4)
    database.add_new_tables(log)
    assert audit.check(log) == result


def test_an_undone_action_leaves_no_entry(log):
    log.execute("BEGIN IMMEDIATE")
    audit.record(log, USER, "UNDONE")
    log.execute("ROLLBACK")
    audit.record(log, USER, "FIVE")
    assert audit.check(log)["entries"] == 5 and found(log) == (None, None)


def test_entries_written_at_the_same_moment_are_all_linked(db, path):
    def write():
        connection = database.connect(path)
        for _ in range(10):
            audit.record(connection, USER, "BUSY")
        connection.close()
    threads = [threading.Thread(target=write) for _ in range(4)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert audit.check(db)["entries"] == 40 and found(db) == (None, None)


def test_the_page_can_ask_for_the_check(client):  # noqa: F811
    assert client.get("/api/audit/check").json()["problem"] is None
    db = database.connect(config.DB_PATH)
    attack(db, "UPDATE audit_log SET event='x' WHERE seq=1")
    db.close()
    answer = client.get("/api/audit/check").json()
    assert (answer["problem"], answer["seq"]) == ("CHANGED", 1)
    assert set(answer) == {"problem", "seq", "entries", "since", "older"}  # nothing about other users' entries
