import pytest
from fastapi.testclient import TestClient

from app import config, db as database, main
from app.ai.client import OllamaModel
from app.money import rupees
from tests.conftest import KEY, StubModel, proposal


PASSWORD = "seven green kites over water"


def sign_up(client, name="Asha", username="asha"):
    done = client.post("/api/sign-up", json={"name": name, "username": username, "password": PASSWORD})
    assert done.status_code == 200, done.json()
    client.headers["X-CSRF-Token"] = done.json()["csrf_token"]


@pytest.fixture
def client(db, path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", path)
    monkeypatch.setenv("APPROVAL_KEY", KEY.hex())
    main.app.dependency_overrides[main.get_model] = lambda: StubModel(
        proposal("TRANSFER", "INR", "500", recipient="PAYEE_1", reason="<script>alert(1)</script>"))
    client = TestClient(main.app, base_url="http://127.0.0.1:8000")
    sign_up(client)
    yield client
    main.app.dependency_overrides.clear()


def ask(client, message="Send ₹500 to Riya"):
    return client.post("/api/chat", json={"message": message}).json()


def test_full_flow(client):
    txn = ask(client)["transaction"]
    url = f"/api/transactions/{txn['id']}"
    assert client.get("/api/account").json()["cash_paise"] == 1_00_000_00
    done = client.post(url + "/approve", json={"details_hash": txn["details_hash"]})
    assert done.status_code == 200 and done.json()["status"] == "EXECUTED"
    assert client.get("/api/account").json()["cash_paise"] == 99_500_00
    assert client.post(url + "/approve", json={"details_hash": txn["details_hash"]}).status_code == 409
    assert client.get("/api/audit").json()[0]["event"] == "TRANSACTION_EXECUTED"
    assert client.get("/api/transactions").json()[0]["id"] == txn["id"]
    assert client.get("/api/history").json()["items"][0] == {
        "id": "cash", "name": "Cash", "price_paise": None, "start": 1_00_000_00, "now": 99_500_00}


def test_wrong_hash_missing_and_rejected(client):
    txn = ask(client)["transaction"]
    url = f"/api/transactions/{txn['id']}"
    assert client.post(url + "/approve", json={"details_hash": "0" * 64}).status_code == 409
    assert client.post(url + "/approve", json={"details_hash": txn["details_hash"], "amount": 1}).status_code == 422
    assert client.post("/api/transactions/nope/approve", json={"details_hash": "0" * 64}).status_code == 404
    assert client.post(url + "/reject").json()["status"] == "REJECTED"


@pytest.mark.parametrize("route", ["/api/chat", "/api/reader", "/api/transactions/x/approve",
                                  "/api/transactions/x/reject", "/api/settings", "/api/settings/renew",
                                  "/api/settings/revoke", "/api/lab", "/api/compare", "/api/transactions/x/cancel"])
def test_changes_need_the_csrf_token(client, route):
    assert client.post(route, json={}, headers={"X-CSRF-Token": "wrong"}).status_code == 403


def test_other_host_names_are_refused(client):
    assert client.get("/api/session", headers={"Host": "evil.example"}).status_code == 400


def test_there_is_no_execute_route(client):
    routes = client.get("/openapi.json").json()["paths"]
    assert not [r for r in routes if "execute" in r]


def test_model_not_running_gives_503_and_creates_nothing(client):
    main.app.dependency_overrides[main.get_model] = lambda: OllamaModel(host="http://127.0.0.1:9")
    assert client.post("/api/chat", json={"message": "Buy 5k of Nifty"}).status_code == 503
    assert client.get("/api/transactions").json() == []


def test_the_page_is_served_with_a_strict_content_policy(client):
    page = client.get("/")
    assert page.status_code == 200 and "default-src 'self'" in page.headers["Content-Security-Policy"]
    assert "innerHTML" not in client.get("/app.js").text


def expire_execute(db):
    db.execute("UPDATE permissions SET expires_at='2020-01-01T00:00:00Z' WHERE capability='EXECUTE'")


def test_an_expired_permission_is_explained_before_and_after_approval(client, db):
    expire_execute(db)
    reply = ask(client)
    assert reply["kind"] == "pending" and "choose Renew in Settings" in reply["warnings"][0]
    txn = reply["transaction"]
    refused = client.post(f"/api/transactions/{txn['id']}/approve", json={"details_hash": txn["details_hash"]})
    assert refused.status_code == 409
    assert refused.json()["detail"] == {"code": "POLICY_BLOCKED", "reasons": reply["warnings"]}
    assert client.get("/api/account").json()["cash_paise"] == 1_00_000_00
    assert client.get("/api/audit").json()[0]["data"] == {"code": "POLICY_BLOCKED", "rules_failed": ["PERM_EXECUTE"]}
    stored = db.execute("SELECT decision FROM policy_evaluations WHERE transaction_id=? AND stage='EXECUTE'",
                        (txn["id"],)).fetchall()
    assert [r["decision"] for r in stored] == ["BLOCK"]


def test_renewing_while_the_approval_is_open_lets_it_execute(client, db):
    expire_execute(db)
    txn = ask(client)["transaction"]
    assert client.post("/api/settings/renew").json()["execute"]["state"] == "active"
    done = client.post(f"/api/transactions/{txn['id']}/approve", json={"details_hash": txn["details_hash"]})
    assert done.status_code == 200 and done.json()["status"] == "EXECUTED"
    assert ask(client)["warnings"] == []


def test_a_limit_lowered_after_the_request_is_named(client, db):
    txn = ask(client)["transaction"]
    db.execute("UPDATE spending_limits SET per_txn_paise=10000")
    refused = client.post(f"/api/transactions/{txn['id']}/approve", json={"details_hash": txn["details_hash"]})
    assert refused.json()["detail"]["reasons"] == ["₹500 is over your ₹100 per-transaction limit."]


def test_a_revoked_permission_says_so(client, db):
    db.execute("UPDATE permissions SET revoked_at='2020-01-01T00:00:00Z' WHERE capability='EXECUTE'")
    assert ask(client)["warnings"] == ["You turned off executing. To allow it for one hour, choose Renew in Settings."]


@pytest.mark.parametrize("message, reply, expected", [
    ("Move ₹20,000 from my liquid fund into the Nifty index fund",
     proposal("SWITCH", "NIFTY50_INDEX", "20000", source_asset="LIQUID_FUND"),
     {"From balance": "₹1,00,000 now, ₹80,000 after", "Into balance": "₹0 now, ₹20,000 after",
      "Cash": "₹1,00,000, no change"}),
    ("Buy ₹5,000 of the Nifty index fund", proposal("BUY", "NIFTY50_INDEX", "5000", source_asset="INR"),
     {"Asset balance": "₹0 now, ₹5,000 after", "Cash": "₹1,00,000 now, ₹95,000 after"}),
    ("Sell ₹3,000 of Infosys", proposal("SELL", "INFY", "3000"),
     {"Asset balance": "₹15,000 now, ₹12,000 after", "Cash": "₹1,00,000 now, ₹1,03,000 after"}),
])
def test_the_card_shows_what_changes_and_execution_matches_it(client, message, reply, expected):
    main.app.dependency_overrides[main.get_model] = lambda: StubModel(reply)
    txn = ask(client, message)["transaction"]
    summary = {r["label"]: r["value"] for r in txn["summary"]}
    assert {k: v for k, v in summary.items() if "balance" in k or k == "Cash"} == expected
    client.post(f"/api/transactions/{txn['id']}/approve", json={"details_hash": txn["details_hash"]})
    account = client.get("/api/account").json()
    values = {rupees(round(h["price_paise"] * h["units_micro"] / 1_000_000)) for h in account["holdings"]}
    values.add(rupees(account["cash_paise"]))
    for text in expected.values():
        assert text.split(", no change")[0].split(" now, ")[-1].removesuffix(" after") in values


def test_the_attack_lab_blocks_everything_and_leaves_the_account_alone(client):
    before = [client.get(f"/api/{p}").json() for p in ("account", "transactions", "audit")]
    lab = client.post("/api/lab").json()
    assert len(lab["hijacked"]) == 10 and all(h["blocked"] for h in lab["hijacked"])
    assert len(lab["tampering"]) == 8 and all(t["blocked"] for t in lab["tampering"])
    layers = {name for row in lab["hijacked"] + lab["tampering"] for name in row["stopped_by"]}
    assert layers == {"Schema check", "Grounding check", "Spending limit", "Allow-list", "Single-use approval",
                      "Approval signature", "Two-minute expiry", "Policy check at execution"}
    assert [client.get(f"/api/{p}").json() for p in ("account", "transactions", "audit")] == before
