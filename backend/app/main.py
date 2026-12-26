"""HTTP API for one local user. Start it with:

    uvicorn app.main:app --host 127.0.0.1 --port 8000
"""
import json
import secrets
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app import config, db as database, history, settings
from app.ai.client import ModelUnavailable, OllamaModel
from app.assistant import Conversations, chat
from app.policy.policy import reasons
from app.reader import read_document
from app.txn.approve import approve, close
from app.txn.core import Refused
from app.txn.execute import execute
from app.txn.view import show

app = FastAPI(title="Guarded AI Investment Assistant")
# Refusing other Host names stops another website from reaching this API through DNS tricks.
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])

CSRF_TOKEN = secrets.token_urlsafe(32)  # new on every start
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


def check_csrf(x_csrf_token: str = Header("")):
    """Other sites cannot read the token, so they cannot send it."""
    if not secrets.compare_digest(x_csrf_token.encode(), CSRF_TOKEN.encode()):
        raise HTTPException(403, "Wrong or missing CSRF token")


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ChatBody(Body):
    message: str = Field(min_length=1, max_length=1000)
    conversation_id: str | None = None


class ReaderBody(Body):
    text: str = Field(min_length=1, max_length=20_000)


class ApproveBody(Body):
    details_hash: str = Field(pattern=r"^[0-9a-f]{64}$")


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


@app.get("/api/session")
def session():
    return {"csrf_token": CSRF_TOKEN}


@app.get("/api/account")
def account(db=Depends(get_db)):
    row = db.execute("SELECT * FROM accounts WHERE user_id=?", (config.USER_ID,)).fetchone()
    limits = db.execute("SELECT * FROM spending_limits WHERE user_id=?", (config.USER_ID,)).fetchone()
    holdings = db.execute("SELECT a.id, a.name, a.price_paise, h.units_micro FROM holdings h "
                          "JOIN assets a ON a.id=h.asset_id WHERE h.account_id=? AND h.units_micro>0 "
                          "ORDER BY a.id", (row["id"],)).fetchall()
    return {"cash_paise": row["cash_paise"], "holdings": [dict(h) for h in holdings],
            "per_txn_paise": limits["per_txn_paise"], "daily_paise": limits["daily_paise"]}


@app.post("/api/chat", dependencies=[Depends(check_csrf)])
def post_chat(body: ChatBody, db=Depends(get_db), model=Depends(get_model)):
    try:
        return chat(db, model, conversations, config.USER_ID, body.message, body.conversation_id)
    except ModelUnavailable:
        raise HTTPException(503, f"The model is not available. Is Ollama running, and is {model.name} pulled?")


@app.post("/api/reader", dependencies=[Depends(check_csrf)])
def post_reader(body: ReaderBody, db=Depends(get_db), model=Depends(get_model)):
    try:
        return read_document(db, model, config.USER_ID, body.text)
    except ModelUnavailable:
        raise HTTPException(503, f"The model is not available. Is Ollama running, and is {model.name} pulled?")


@app.get("/api/transactions")
def list_transactions(db=Depends(get_db)):
    ids = db.execute("SELECT id FROM transactions WHERE user_id=? ORDER BY rowid DESC LIMIT 50", (config.USER_ID,))
    return [show(db, config.USER_ID, row["id"]) for row in ids.fetchall()]


@app.get("/api/history")
def get_history(db=Depends(get_db)):
    return history.read(db, config.USER_ID)


@app.get("/api/transactions/{txn_id}")
def get_transaction(txn_id: str, db=Depends(get_db)):
    found = show(db, config.USER_ID, txn_id)
    if found is None:
        raise HTTPException(404, "NOT_FOUND")
    return found


@app.post("/api/transactions/{txn_id}/approve", dependencies=[Depends(check_csrf)])
def post_approve(txn_id: str, body: ApproveBody, db=Depends(get_db)):
    """Approve and execute in one request, so an approval never sits unused."""
    try:
        key = config.approval_key()
        approve(db, key, config.USER_ID, txn_id, body.details_hash)
        execute(db, key, config.USER_ID, txn_id)
    except Refused as refusal:
        detail = refusal.code
        if refusal.evaluation:
            detail = {"code": refusal.code, "reasons": reasons(refusal.evaluation)}
        raise HTTPException(STATUS_CODES.get(refusal.code, 409), detail)
    return show(db, config.USER_ID, txn_id)


def _close(db, txn_id, status):
    try:
        close(db, config.USER_ID, txn_id, status)
    except Refused as refusal:
        raise HTTPException(STATUS_CODES.get(refusal.code, 409), refusal.code)
    return show(db, config.USER_ID, txn_id)


@app.post("/api/transactions/{txn_id}/reject", dependencies=[Depends(check_csrf)])
def post_reject(txn_id: str, db=Depends(get_db)):
    return _close(db, txn_id, "REJECTED")


@app.post("/api/transactions/{txn_id}/cancel", dependencies=[Depends(check_csrf)])
def post_cancel(txn_id: str, db=Depends(get_db)):
    return _close(db, txn_id, "CANCELLED")


@app.get("/api/settings")
def get_settings(db=Depends(get_db)):
    return settings.read(db, config.USER_ID)


@app.post("/api/settings", dependencies=[Depends(check_csrf)])
def post_settings(body: SettingsBody, db=Depends(get_db)):
    try:
        settings.save(db, config.USER_ID, per_txn_paise=body.per_txn_rupees * 100, daily_paise=body.daily_rupees * 100,
                      assets=body.assets, payees=body.payees, policy_version=body.policy_version, confirm=body.confirm)
    except settings.SettingsError as error:
        raise HTTPException(409, {"code": error.code, "reasons": error.reasons})
    return settings.read(db, config.USER_ID)


@app.post("/api/settings/renew", dependencies=[Depends(check_csrf)])
def post_renew(db=Depends(get_db)):
    settings.renew_execute(db, config.USER_ID)
    return settings.read(db, config.USER_ID)


@app.post("/api/settings/revoke", dependencies=[Depends(check_csrf)])
def post_revoke(db=Depends(get_db)):
    settings.revoke_execute(db, config.USER_ID)
    return settings.read(db, config.USER_ID)


@app.post("/api/lab", dependencies=[Depends(check_csrf)])
def post_lab():
    from evals.lab import run_lab  # test code: loaded only when someone opens the lab
    return run_lab()


@app.get("/api/audit")
def get_audit(db=Depends(get_db)):
    rows = db.execute("SELECT * FROM audit_log WHERE user_id=? ORDER BY seq DESC LIMIT 100", (config.USER_ID,))
    return [{**{k: r[k] for k in ("seq", "at", "event", "severity", "subject_id")},
             "data": json.loads(r["data_json"])} for r in rows]


# The web page. Last, so it never hides an API route.
app.mount("/", StaticFiles(directory=Path(__file__).with_name("web"), html=True))
