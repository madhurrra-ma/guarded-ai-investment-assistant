"""Append-only event log. Only the fields below may be stored, so private text cannot leak in.

Every entry gets a link: a signature over the entry and the link before it. Changing, removing or moving an old entry
breaks the links, and nobody can make new ones without the key in .env. The end of the log is signed too.
"""
import hashlib
import hmac
import json

from app import clock, config

ALLOWED = {"code", "status", "action", "rules_failed", "stage", "model", "missing", "kinds", "changed", "risks"}
COLUMNS = ("seq", "at", "user_id", "event", "severity", "subject_id", "data_json")
BROKEN = "broken"  # used instead of the last link when the end of the log was edited, so the damage stays visible


def _sign(kind: str, *parts) -> str:
    # The kind keeps a signature made for one purpose from being used for another.
    return hmac.new(config.approval_key(), json.dumps([kind, *parts]).encode(), hashlib.sha256).hexdigest()


def _link(before: str, entry) -> str:
    return _sign("log entry", before, *(entry[c] for c in COLUMNS))


def _save_end(db, seq, link, since, older) -> None:
    db.execute("INSERT OR REPLACE INTO audit_end VALUES (1,?,?,?,?,?)",
               (seq, link, since, older, _sign("log end", seq, link, since, older)))


def _read_end(db):
    """The end of the log, or None if it is missing or someone edited it."""
    end = db.execute("SELECT * FROM audit_end").fetchone()
    if end and hmac.compare_digest(end["signature"], _sign("log end", end["seq"], end["link"], end["since"], end["older"])):
        return end
    return None


def start_links(db) -> None:
    """Link a log that has no links yet. What happened to its entries before this moment cannot be known."""
    db.execute("BEGIN IMMEDIATE")
    try:
        if not db.execute("SELECT 1 FROM audit_links UNION ALL SELECT 1 FROM audit_end").fetchone():
            seq, link, entries = 0, "", db.execute("SELECT * FROM audit_log ORDER BY seq").fetchall()
            for entry in entries:
                seq, link = entry["seq"], _link(link, entry)
                db.execute("INSERT INTO audit_links VALUES (?,?)", (seq, link))
            _save_end(db, seq, link, clock.now(), len(entries))
        db.execute("COMMIT")
    except Exception:
        db.execute("ROLLBACK")
        raise


def record(db, user_id, event, severity="INFO", subject=None, **data) -> None:
    unknown = set(data) - ALLOWED
    if unknown:
        raise ValueError(f"Fields not allowed in the audit log: {sorted(unknown)}")
    if db.in_transaction:  # the entry is saved or undone together with what it describes
        return _append(db, user_id, event, severity, subject, data)
    db.execute("BEGIN IMMEDIATE")  # one writer at a time, so two entries cannot get the same link before them
    try:
        _append(db, user_id, event, severity, subject, data)
        db.execute("COMMIT")
    except Exception:
        db.execute("ROLLBACK")
        raise


def _append(db, user_id, event, severity, subject, data) -> None:
    seq = db.execute("INSERT INTO audit_log (at,user_id,event,severity,subject_id,data_json) VALUES (?,?,?,?,?,?)",
                     (clock.now(), user_id, event, severity, subject, json.dumps(data))).lastrowid
    entry = db.execute("SELECT * FROM audit_log WHERE seq=?", (seq,)).fetchone()
    end = _read_end(db)
    link = _link(end["link"] if end else BROKEN, entry)
    db.execute("INSERT OR REPLACE INTO audit_links VALUES (?,?)", (seq, link))
    _save_end(db, seq, link, end["since"] if end else clock.now(), end["older"] if end else 0)


def check(db) -> dict:
    """Follow the links from the first entry to the last. Stops at the first problem.

    problem: None, CHANGED (edited, moved, or not written by this app), REMOVED or END_REMOVED. seq says where.
    """
    db.execute("BEGIN")  # so that an entry written at this moment is seen completely or not at all
    try:
        entries = db.execute("SELECT l.*, k.link FROM audit_log l LEFT JOIN audit_links k ON k.seq=l.seq "
                             "ORDER BY l.seq").fetchall()
        end = _read_end(db)
    finally:
        db.execute("COMMIT")
    result = {"entries": len(entries), "since": end["since"] if end else None, "older": end["older"] if end else None}
    before = ""
    for number, entry in enumerate(entries, start=1):  # the database numbers entries 1, 2, 3 without gaps
        if entry["seq"] != number:
            return {**result, "problem": "REMOVED", "seq": number}
        if not hmac.compare_digest(entry["link"] or "", _link(before, entry)):
            return {**result, "problem": "CHANGED", "seq": number}
        before = entry["link"]
    if not end or (end["seq"], end["link"]) != (len(entries), before):
        return {**result, "problem": "END_REMOVED", "seq": len(entries) + 1}
    return {**result, "problem": None, "seq": None}
