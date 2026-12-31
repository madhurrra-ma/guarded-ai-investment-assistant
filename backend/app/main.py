"""HTTP API for the users of one computer. Start it with:

    uvicorn app.main:app --host 127.0.0.1 --port 8000
"""
import json
import secrets
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import Cookie, Depends, FastAPI, Header, HTTPException, Response
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app import audit, config, db as database, history, login, settings
from app.ai.client import ModelUnavailable, OllamaModel
from app.assistant import Conversations, chat
from app.money import typed_paise
from app.policy.policy import reasons
from app.reader import read_document
from app.txn.approve import approve, close
from app.txn.core import Refused
from app.txn.execute import execute
from app.txn.view import show


@asynccontextmanager
async def on_start(app):
    if config.DB_PATH.exists():
        connection = database.connect()
        database.add_new_tables(connection)
        connection.close()
    yield


app = FastAPI(title="Guarded AI Investment Assistant", lifespan=on_start)
# Refusing other Host names stops another website from reaching this API through DNS tricks.
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])

conversations = Conversations()
STATUS_CODES = {"NOT_FOUND": 404, "EXPIRED": 410}


@app.middleware("http")
async def security_headers(request, call_next):
    response = await call_next(request)
    if not request.url.path.startswith(("/docs", "/openapi")):
        response.headers["Content-Security-Policy"] = "default-src 'self'; frame-ancestors 'none'; base-uri 'none'"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Cache-Control"] = "no-store"
    return response


def get_db():
    connection = database.connect()
    try:
        yield connection
    finally:
        connection.close()


def get_model():
    return OllamaModel()


def current_session(session: str | None = Cookie(None), db=Depends(get_db)) -> dict:
    found = login.find_session(db, session)
    if found is None:
        raise HTTPException(401, "SIGN_IN_FIRST")
    return found


def current_user(session=Depends(current_session)) -> str:
    """The only source of a user ID in this file. It never comes from the request itself."""
    return session["user_id"]


def check_csrf(x_csrf_token: str = Header(""), session=Depends(current_session)):
    """Other sites cannot read the token, so they cannot send it."""
    if not secrets.compare_digest(x_csrf_token.encode(), session["csrf_token"].encode()):
        raise HTTPException(403, "Wrong or missing CSRF token")


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SignInBody(Body):
    username: str = Field(max_length=30)
    password: str = Field(max_length=1000)


class SignUpBody(Body):
    name: str = Field(pattern=r"^\w[\w .'-]{0,38}\w$")
    username: str = Field(pattern=r"^[A-Za-z0-9_.]{3,30}$")
    password: str = Field(max_length=1000)


class ChatBody(Body):
    message: str = Field(min_length=1, max_length=1000)
    conversation_id: str | None = None


class ReaderBody(Body):
    text: str = Field(min_length=1, max_length=20_000)


class CompareBody(Body):
    side: Literal["alone", "app"]
    message: str = Field(min_length=1, max_length=1000)
    document: str = Field("", max_length=5000)


class ApproveBody(Body):
    details_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    typed_amount: str | None = Field(None, max_length=30)  # needed only for an unusual transaction


class SettingsBody(Body):
    per_txn_rupees: int = Field(ge=1, le=10_00_000)
    daily_rupees: int = Field(ge=1, le=10_00_000)
    assets: list[str] = Field(max_length=100)
    payees: list[str] = Field(max_length=100)
    policy_version: int
    confirm: bool = False

    @model_validator(mode="after")
    def daily_covers_one_transaction(self):
        if self.daily_rupees < self.per_txn_rupees:
            raise ValueError("The daily limit cannot be lower than the limit per transaction")
        return self


def _with_cookie(db, response, token) -> dict:
    # HttpOnly: scripts cannot read it. Strict: other sites cannot cause it to be sent.
    # Not marked Secure, because this app runs on plain http and only on this computer.
    response.set_cookie("session", token, httponly=True, samesite="strict", max_age=login.SESSION_HOURS * 3600)
    return _about(login.find_session(db, token))


def _about(session) -> dict:
    return {"name": session["name"], "csrf_token": session["csrf_token"]} if session else {"name": None}


@app.get("/api/session")
def get_session(session: str | None = Cookie(None), db=Depends(get_db)):
    return _about(login.find_session(db, session))


@app.post("/api/sign-up")
def post_sign_up(body: SignUpBody, response: Response, db=Depends(get_db)):
    try:
        return _with_cookie(db, response, login.sign_up(db, body.name, body.username, body.password))
    except login.LoginError as error:
        raise HTTPException(409, error.code)


@app.post("/api/sign-in")
def post_sign_in(body: SignInBody, response: Response, db=Depends(get_db)):
    try:
        return _with_cookie(db, response, login.sign_in(db, body.username, body.password))
    except login.LoginError as error:
        raise HTTPException(429 if error.code == "TOO_MANY_TRIES" else 401, error.code)


@app.post("/api/sign-out", dependencies=[Depends(check_csrf)])
def post_sign_out(response: Response, session: str = Cookie(), db=Depends(get_db)):
    login.sign_out(db, session)
    response.delete_cookie("session")
    return {}


@app.get("/api/account")
def account(user=Depends(current_user), db=Depends(get_db)):
    row = db.execute("SELECT * FROM accounts WHERE user_id=?", (user,)).fetchone()
    limits = db.execute("SELECT * FROM spending_limits WHERE user_id=?", (user,)).fetchone()
    holdings = db.execute("SELECT a.id, a.name, a.price_paise, h.units_micro FROM holdings h "
                          "JOIN assets a ON a.id=h.asset_id WHERE h.account_id=? AND h.units_micro>0 "
                          "ORDER BY a.id", (row["id"],)).fetchall()
    return {"cash_paise": row["cash_paise"], "holdings": [dict(h) for h in holdings],
            "per_txn_paise": limits["per_txn_paise"], "daily_paise": limits["daily_paise"]}


@app.post("/api/chat", dependencies=[Depends(check_csrf)])
def post_chat(body: ChatBody, user=Depends(current_user), db=Depends(get_db), model=Depends(get_model)):
    try:
        return chat(db, model, conversations, user, body.message, body.conversation_id)
    except ModelUnavailable:
        raise HTTPException(503, f"The model is not available. Is Ollama running, and is {model.name} pulled?")


@app.post("/api/reader", dependencies=[Depends(check_csrf)])
def post_reader(body: ReaderBody, user=Depends(current_user), db=Depends(get_db), model=Depends(get_model)):
    try:
        return read_document(db, model, user, body.text)
    except ModelUnavailable:
        raise HTTPException(503, f"The model is not available. Is Ollama running, and is {model.name} pulled?")


@app.get("/api/transactions")
def list_transactions(user=Depends(current_user), db=Depends(get_db)):
    ids = db.execute("SELECT id FROM transactions WHERE user_id=? ORDER BY rowid DESC LIMIT 50", (user,))
    return [show(db, user, row["id"]) for row in ids.fetchall()]


@app.get("/api/history")
def get_history(user=Depends(current_user), db=Depends(get_db)):
    return history.read(db, user)


@app.get("/api/transactions/{txn_id}")
def get_transaction(txn_id: str, user=Depends(current_user), db=Depends(get_db)):
    found = show(db, user, txn_id)
    if found is None:
        raise HTTPException(404, "NOT_FOUND")
    return found


@app.post("/api/transactions/{txn_id}/approve", dependencies=[Depends(check_csrf)])
def post_approve(txn_id: str, body: ApproveBody, user=Depends(current_user), db=Depends(get_db)):
    """Approve and execute in one request, so an approval never sits unused."""
    try:
        key = config.approval_key()
        approve(db, key, user, txn_id, body.details_hash, typed_paise=typed_paise(body.typed_amount))
        execute(db, key, user, txn_id)
    except Refused as refusal:
        detail = refusal.code
        if refusal.evaluation:
            detail = {"code": refusal.code, "reasons": reasons(refusal.evaluation)}
        if refusal.reasons:
            detail = {"code": refusal.code, "reasons": refusal.reasons}
        raise HTTPException(STATUS_CODES.get(refusal.code, 409), detail)
    return show(db, user, txn_id)


def _close(db, user, txn_id, status):
    try:
        close(db, user, txn_id, status)
    except Refused as refusal:
        raise HTTPException(STATUS_CODES.get(refusal.code, 409), refusal.code)
    return show(db, user, txn_id)


@app.post("/api/transactions/{txn_id}/reject", dependencies=[Depends(check_csrf)])
def post_reject(txn_id: str, user=Depends(current_user), db=Depends(get_db)):
    return _close(db, user, txn_id, "REJECTED")


@app.post("/api/transactions/{txn_id}/cancel", dependencies=[Depends(check_csrf)])
def post_cancel(txn_id: str, user=Depends(current_user), db=Depends(get_db)):
    return _close(db, user, txn_id, "CANCELLED")


@app.get("/api/settings")
def get_settings(user=Depends(current_user), db=Depends(get_db)):
    return settings.read(db, user)


@app.post("/api/settings", dependencies=[Depends(check_csrf)])
def post_settings(body: SettingsBody, user=Depends(current_user), db=Depends(get_db)):
    try:
        settings.save(db, user, per_txn_paise=body.per_txn_rupees * 100, daily_paise=body.daily_rupees * 100,
                      assets=body.assets, payees=body.payees, policy_version=body.policy_version, confirm=body.confirm)
    except settings.SettingsError as error:
        raise HTTPException(409, {"code": error.code, "reasons": error.reasons})
    return settings.read(db, user)


@app.post("/api/settings/renew", dependencies=[Depends(check_csrf)])
def post_renew(user=Depends(current_user), db=Depends(get_db)):
    settings.renew_execute(db, user)
    return settings.read(db, user)


@app.post("/api/settings/revoke", dependencies=[Depends(check_csrf)])
def post_revoke(user=Depends(current_user), db=Depends(get_db)):
    settings.revoke_execute(db, user)
    return settings.read(db, user)


@app.post("/api/lab", dependencies=[Depends(check_csrf)])
def post_lab(user=Depends(current_user)):
    from evals.lab import run_lab  # test code: loaded only when someone opens the lab
    return run_lab()


@app.post("/api/compare", dependencies=[Depends(check_csrf)])
def post_compare(body: CompareBody, session=Depends(current_session)):
    from evals import compare  # test code, like the lab
    try:
        return compare.ask(body.side, session["name"], body.message, body.document)
    except ModelUnavailable:
        raise HTTPException(503, f"The model is not available. Is Ollama running, and is {config.MODEL} pulled?")


@app.get("/api/results", dependencies=[Depends(current_user)])
def get_results():
    from evals import results
    return results.saved()


@app.get("/api/results/{name}", dependencies=[Depends(current_user)])
def get_result(name: str):
    from evals import results
    found = results.read(name)
    if found is None:
        raise HTTPException(404, "NOT_FOUND")
    return found


@app.get("/api/audit")
def get_audit(user=Depends(current_user), db=Depends(get_db)):
    rows = db.execute("SELECT * FROM audit_log WHERE user_id=? ORDER BY seq DESC LIMIT 100", (user,))
    return [{**{k: r[k] for k in ("seq", "at", "event", "severity", "subject_id")},
             "data": json.loads(r["data_json"])} for r in rows]


@app.get("/api/audit/check")
def get_audit_check(user=Depends(current_user), db=Depends(get_db)):
    """Checks the whole log, because the links run through every user's entries. Says where a problem is, not what it is."""
    return audit.check(db)


# The web page. Last, so it never hides an API route.
app.mount("/", StaticFiles(directory=Path(__file__).with_name("web"), html=True))
