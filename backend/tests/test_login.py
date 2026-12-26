import pytest
from fastapi.testclient import TestClient

from app import clock, config, db as database, login, main, seed
from tests.conftest import NOW, USER
from tests.test_api import PASSWORD, ask, client, sign_up  # noqa: F401

OPEN = {("GET", "/api/session"), ("POST", "/api/sign-up"), ("POST", "/api/sign-in")}


def browser():
    return TestClient(main.app, base_url="http://127.0.0.1:8000")


@pytest.fixture
def other(client):  # noqa: F811
    second = browser()
    sign_up(second, "Bala", "bala")
    return second


def sign_in(b, username="asha", password=PASSWORD):
    return b.post("/api/sign-in", json={"username": username, "password": password})


def test_every_other_route_needs_a_session(client):  # noqa: F811
    stranger, checked = browser(), 0
    for path, methods in client.get("/openapi.json").json()["paths"].items():
        for method in methods:
            if (method.upper(), path) not in OPEN:
                reply = stranger.request(method, path.replace("{txn_id}", "txn_1"), json={}, headers={"X-CSRF-Token": "x"})
                assert (reply.status_code, reply.json()["detail"]) == (401, "SIGN_IN_FIRST"), path
                checked += 1
    assert checked >= 14


def test_a_user_cannot_see_or_use_another_account(client, other):  # noqa: F811
    txn = ask(client)["transaction"]
    url = f"/api/transactions/{txn['id']}"
    assert other.get(url).status_code == 404
    for action in ("approve", "reject", "cancel"):
        assert other.post(f"{url}/{action}", json={"details_hash": txn["details_hash"]}).status_code == 404
    assert other.get("/api/transactions").json() == [] and other.get("/api/history").json()["entries"] == []
    assert not [e for e in other.get("/api/audit").json() if e["subject_id"] == txn["id"]]
    assert client.post(url + "/approve", json={"details_hash": txn["details_hash"]}).status_code == 200
    assert client.get("/api/account").json()["cash_paise"] == 99_500_00
    assert other.get("/api/account").json()["cash_paise"] == 1_00_000_00


def test_rules_and_payees_belong_to_one_user(client, other):  # noqa: F811
    mine, theirs = (b.get("/api/settings").json() for b in (client, other))
    assert not {p["id"] for p in mine["payees"]} & {p["id"] for p in theirs["payees"]}
    rules = {"per_txn_rupees": 100, "daily_rupees": 200, "assets": [], "policy_version": 1}
    assert other.post("/api/settings", json={**rules, "payees": ["pay_1"], "confirm": True}).status_code == 409
    assert other.post("/api/settings", json={**rules, "payees": []}).status_code == 200
    assert client.get("/api/settings").json() == mine
    assert ask(other)["kind"] == "blocked" and ask(client)["kind"] == "pending"


def test_an_open_question_cannot_be_continued_by_someone_else():
    from app.assistant import Conversations
    talks = Conversations()
    talks.keep("usr_a", "con_1", [{"role": "user", "content": "private"}])
    assert talks.get("usr_b", "con_1")[1] == [] and talks.get("usr_a", "con_1")[1]


def test_a_csrf_token_of_another_user_is_refused(client, other):  # noqa: F811
    headers = {"X-CSRF-Token": other.headers["X-CSRF-Token"]}
    assert client.post("/api/settings/renew", headers=headers).status_code == 403


def test_the_database_holds_no_password_and_no_token(client, db):  # noqa: F811
    everything = "\n".join(db.iterdump())
    assert PASSWORD not in everything and client.cookies["session"] not in everything
    assert login.hash_password(PASSWORD) != login.hash_password(PASSWORD)  # a new salt each time


def test_the_cookie_is_hidden_from_scripts_and_other_sites(client):  # noqa: F811
    cookie = sign_in(browser()).headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie


def test_signing_out_ends_the_session(client):  # noqa: F811
    token = client.cookies["session"]
    assert client.post("/api/sign-out").status_code == 200
    thief = browser()
    thief.cookies.set("session", token)
    assert thief.get("/api/account").status_code == 401
    assert sign_in(client).json()["name"] == "Asha"


def test_a_session_ends_after_twelve_hours(client, db, monkeypatch):  # noqa: F811
    later = clock.plus(clock.now(), hours=12)
    monkeypatch.setattr(clock, "now", lambda: later)
    assert client.get("/api/account").status_code == 401


def test_wrong_name_and_wrong_password_look_the_same(client):  # noqa: F811
    replies = [sign_in(browser(), "asha", "wrong"), sign_in(browser(), "nobody", "wrong")]
    assert [(r.status_code, r.json()) for r in replies] == [(401, {"detail": "WRONG_LOGIN"})] * 2


def test_five_wrong_tries_stop_even_the_right_password_for_a_while(client, monkeypatch):  # noqa: F811
    b = browser()
    assert [sign_in(b, password="wrong").status_code for _ in range(6)] == [401] * 5 + [429]
    assert sign_in(b).status_code == 429
    later = clock.plus(clock.now(), minutes=15)
    monkeypatch.setattr(clock, "now", lambda: later)
    assert sign_in(b).status_code == 200


@pytest.mark.parametrize("password", ["short", "aaaaaaaaaaaaaaaaaaaa", "123456789012345", "passwordpassword", "bala1234567890123", "x" * 129])
def test_easy_passwords_are_refused(client, password):  # noqa: F811
    reply = browser().post("/api/sign-up", json={"name": "Bala", "username": "bala", "password": password})
    assert (reply.status_code, reply.json()["detail"]) == (409, "WEAK_PASSWORD")


def test_a_username_is_taken_whatever_its_capitals(client):  # noqa: F811
    reply = browser().post("/api/sign-up", json={"name": "X Y", "username": "ASHA", "password": PASSWORD})
    assert reply.json()["detail"] == "USERNAME_TAKEN"


def test_a_form_on_another_site_cannot_sign_in(client):  # noqa: F811
    body = f'{{"username":"asha","password":"{PASSWORD}"}}'
    reply = browser().post("/api/sign-in", content=body, headers={"Content-Type": "text/plain"})
    assert reply.status_code == 422 and "set-cookie" not in reply.headers


def test_an_old_database_keeps_its_data_for_the_first_user(tmp_path, monkeypatch):
    path = tmp_path / "old.db"
    old = database.connect(path)
    old.executescript(database.SCHEMA.read_text(encoding="utf-8"))  # as before login
    seed.seed(old, USER, NOW)
    old.execute("UPDATE accounts SET cash_paise=777")
    monkeypatch.setattr(config, "DB_PATH", path)
    with browser() as first:  # "with" runs the start-up code
        sign_up(first, "Asha", "asha")
        assert first.get("/api/account").json()["cash_paise"] == 777
    old.close()
