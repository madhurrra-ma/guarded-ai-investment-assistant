"""Edit the security log like someone who has the database file, and watch the app notice.

    python -m evals.log_demo

Every edit is made on a temporary copy, so your own log is not touched.
"""
import sys
import tempfile
from pathlib import Path

from app import audit, config, db as database

EDITS = [  # what the attacker does, and the SQL for it
    ("Nothing", ""),
    ("Changes entry 2", "UPDATE audit_log SET event='NOTHING_HAPPENED' WHERE seq=2"),
    ("Removes entry 2", "DELETE FROM audit_log WHERE seq=2; DELETE FROM audit_links WHERE seq=2"),
    ("Removes entry 2 and closes the gap", """DELETE FROM audit_log WHERE seq=2; DELETE FROM audit_links WHERE seq=2;
        UPDATE audit_log SET seq=-(seq-1) WHERE seq>2; UPDATE audit_log SET seq=-seq WHERE seq<0;
        UPDATE audit_links SET seq=-(seq-1) WHERE seq>2; UPDATE audit_links SET seq=-seq WHERE seq<0"""),
    ("Swaps entries 1 and 2", """UPDATE audit_log SET seq=-seq WHERE seq<3; UPDATE audit_log SET seq=3+seq WHERE seq<0;
        UPDATE audit_links SET seq=-seq WHERE seq<3; UPDATE audit_links SET seq=3+seq WHERE seq<0"""),
    ("Adds an entry", """INSERT INTO audit_log (at,event,severity,data_json)
        VALUES ('2027-01-01T00:00:00Z','SIGNED_IN','INFO','{}')"""),
    ("Removes the newest entry", """DELETE FROM audit_log WHERE seq=(SELECT MAX(seq) FROM audit_log);
        DELETE FROM audit_links WHERE seq=(SELECT MAX(seq) FROM audit_links)"""),
]


def attack(db, sql: str) -> dict:
    """Make one edit and return what the check says. The triggers do not stop someone who has the file."""
    db.executescript("DROP TRIGGER IF EXISTS audit_no_update; DROP TRIGGER IF EXISTS audit_no_delete;" + sql)
    return audit.check(db)


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")  # so names print on Windows
    if not config.DB_PATH.exists():
        sys.exit("No database yet. Run: python -m app.setup")
    real = database.connect()
    database.add_new_tables(real)
    if real.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0] < 3:
        sys.exit("The log needs 3 entries first. Sign in and ask the assistant for something.")
    for name, sql in EDITS:
        with tempfile.TemporaryDirectory() as folder:
            copy = database.connect(Path(folder) / "copy.db")
            real.backup(copy)
            found = attack(copy, sql)
            copy.close()
        print(f"{name + ':':<37}", f"{found['problem']} at entry {found['seq']}" if found["problem"] else "log is fine")
    real.close()


if __name__ == "__main__":
    main()
