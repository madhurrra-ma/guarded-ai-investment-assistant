"""Append-only event log. Only the fields below may be stored, so private text cannot leak in."""
import json

from app import clock

ALLOWED = {"code", "status", "action", "rules_failed", "stage", "model", "missing", "kinds", "changed", "risks"}


def record(db, user_id, event, severity="INFO", subject=None, **data) -> None:
    unknown = set(data) - ALLOWED
    if unknown:
        raise ValueError(f"Fields not allowed in the audit log: {sorted(unknown)}")
    db.execute("INSERT INTO audit_log (at,user_id,event,severity,subject_id,data_json) VALUES (?,?,?,?,?,?)",
               (clock.now(), user_id, event, severity, subject, json.dumps(data)))
