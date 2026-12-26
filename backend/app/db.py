import sqlite3
from pathlib import Path

from app import config

SCHEMA = Path(__file__).with_name("schema.sql")
LOGIN = Path(__file__).with_name("login.sql")


def connect(path=None) -> sqlite3.Connection:
    # isolation_level=None: we write BEGIN and COMMIT ourselves.
    db = sqlite3.connect(path or config.DB_PATH, isolation_level=None,
                         check_same_thread=False, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")  # SQLite forgets this on every new connection
    return db


def create_tables(db) -> None:
    db.executescript(SCHEMA.read_text(encoding="utf-8"))
    add_login_tables(db)


def add_login_tables(db) -> None:
    """Safe to run again. A database from before login keeps its data."""
    db.executescript(LOGIN.read_text(encoding="utf-8"))
