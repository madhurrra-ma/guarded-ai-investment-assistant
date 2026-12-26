import ast
from pathlib import Path

import pytest

from app import setup
from tests.test_api import ask, client  # noqa: F401

RULES = {"per_txn_rupees": 25_000, "daily_rupees": 50_000, "assets": ["LIQUID_FUND", "NIFTY50_INDEX", "INFY"],
         "payees": ["pay_1"], "policy_version": 1}


def test_reading_and_tightening(client):
    before = client.get("/api/settings").json()
    assert before["execute"]["state"] == "active" and [p["allowed"] for p in before["payees"]] == [False, True]
    txn = ask(client)["transaction"]
    saved = client.post("/api/settings", json={**RULES, "per_txn_rupees": 400})
    assert saved.json()["per_txn_paise"] == 400_00 and saved.json()["policy_version"] == 2
    assert client.get("/api/audit").json()[0]["data"] == {"changed": ["per_txn_lowered"]}
    refused = client.post(f"/api/transactions/{txn['id']}/approve", json={"details_hash": txn["details_hash"]})
    assert refused.json()["detail"]["reasons"] == ["₹500 is over your ₹400 per-transaction limit."]


def test_looser_rules_need_a_confirmation(client):
    looser = {**RULES, "daily_rupees": 60_000, "payees": ["pay_1", "pay_2"]}
    refused = client.post("/api/settings", json=looser)
    assert refused.status_code == 409
    assert refused.json()["detail"] == {"code": "CONFIRM_LOOSER", "reasons": ["Your daily limit goes up.", "Karan becomes allowed."]}
    assert client.get("/api/settings").json()["policy_version"] == 1
    assert client.post("/api/settings", json={**looser, "confirm": True}).status_code == 200
    entry = client.get("/api/audit").json()[0]
    assert (entry["event"], entry["severity"], entry["data"]) == \
        ("RULES_CHANGED", "WARN", {"changed": ["daily_raised", "payees_added"]})


@pytest.mark.parametrize("change, status", [
    ({"policy_version": 7}, 409), ({"assets": ["GOLD"], "confirm": True}, 409), ({"per_txn_rupees": 0}, 422),
    ({"daily_rupees": 10}, 422), ({"per_txn_rupees": "25000"}, 200), ({"per_txn_rupees": 1.5}, 422), ({"extra": 1}, 422)])
def test_bad_or_stale_changes(client, change, status):
    assert client.post("/api/settings", json={**RULES, **change}).status_code == status
    assert client.get("/api/settings").json()["policy_version"] == 1


def test_saving_nothing_new_changes_and_logs_nothing(client):
    client.post("/api/settings", json=RULES)
    assert client.get("/api/settings").json()["policy_version"] == 1 and [e["event"] for e in client.get("/api/audit").json()] == ["SIGNED_UP"]


def test_revoke_stops_an_open_approval_and_renew_restores_it(client):
    txn = ask(client)["transaction"]
    assert client.post("/api/settings/revoke").json()["execute"]["state"] == "revoked"
    assert client.post(f"/api/transactions/{txn['id']}/approve", json={"details_hash": txn["details_hash"]}).status_code == 409
    setup.renew()
    assert client.get("/api/settings").json()["execute"]["state"] == "active"
    assert [e["event"] for e in client.get("/api/audit").json()][0] == "PERMISSION_RENEWED"


def test_the_model_side_never_imports_the_settings():
    app = Path(__file__).parent.parent / "app"
    for file in [app / "assistant.py", app / "reader.py", *(app / "ai").glob("*.py")]:
        for node in ast.walk(ast.parse(file.read_text(encoding="utf-8"))):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                names = [a.name for a in node.names] + [getattr(node, "module", "") or ""]
                assert not any("settings" in n for n in names), file
