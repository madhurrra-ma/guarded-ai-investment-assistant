"""Sign up, sign in and sign out. The only file that handles passwords.

A password is stored as a slow, salted hash, so a stolen database does not show it. A session is a random token in a
cookie. The database keeps only its hash, so a stolen database cannot be used to sign in either.
"""
import hashlib
import hmac
import secrets

from app import audit, clock, config, seed

SESSION_HOURS = 12
MIN_PASSWORD, MAX_PASSWORD = 15, 128  # NIST SP 800-63B-4: length matters, forced symbols do not
MAX_FAILURES, WINDOW_MINUTES = 5, 15
SCRYPT = {"n": 2**15, "r": 8, "p": 3}  # from the OWASP password storage cheat sheet. Needs 32 MB and about 0.2 s


class LoginError(Exception):
    """code: WEAK_PASSWORD, USERNAME_TAKEN, WRONG_LOGIN or TOO_MANY_TRIES."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    key = hashlib.scrypt(password.encode(), salt=salt, maxmem=2**26, dklen=32, **SCRYPT)
    return f"{salt.hex()}:{key.hex()}"


def password_matches(password: str, stored: str) -> bool:
    return hmac.compare_digest(hash_password(password, bytes.fromhex(stored.split(":")[0])), stored)


# Checked when the username does not exist, so that both cases take the same time.
NOBODY = "00" * 16 + ":" + "00" * 32


def _too_easy(password: str, username: str) -> bool:
    text = password.lower()
    return (not MIN_PASSWORD <= len(password) <= MAX_PASSWORD or len(set(text)) < 6
            or text.replace(username, "").strip("0123456789 ") in ("", "password", "passwordpassword")
            or text in "12345678901234567890" or text in "qwertyuiopasdfghjklzxcvbnm")


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()  # fast is fine here: a random token cannot be guessed


def _start_session(db, user_id) -> str:
    token = secrets.token_urlsafe(32)
    db.execute("DELETE FROM sessions WHERE expires_at<=?", (clock.now(),))
    db.execute("INSERT INTO sessions VALUES (?,?,?,?)", (
        _token_hash(token), user_id, secrets.token_urlsafe(32), clock.plus(clock.now(), hours=SESSION_HOURS)))
    return token


def sign_up(db, name: str, username: str, password: str) -> str:
    """Create a user with their own demo account and return a session token.

    The first person to sign up takes over the account that the setup command made.
    """
    username = username.lower()
    if _too_easy(password, username):
        raise LoginError("WEAK_PASSWORD")
    password_hash = hash_password(password)
    db.execute("BEGIN IMMEDIATE")
    try:
        if db.execute("SELECT 1 FROM logins WHERE username=?", (username,)).fetchone():
            raise LoginError("USERNAME_TAKEN")
        first = not db.execute("SELECT 1 FROM logins").fetchone()
        if first and db.execute("SELECT 1 FROM users WHERE id=?", (config.USER_ID,)).fetchone():
            user_id = config.USER_ID
            db.execute("UPDATE users SET display_name=? WHERE id=?", (name, user_id))
        else:
            user_id = "usr_" + secrets.token_hex(8)
            seed.add_user(db, user_id, name, clock.now())
        db.execute("INSERT INTO logins VALUES (?,?,?)", (user_id, username, password_hash))
        audit.record(db, user_id, "SIGNED_UP")
        token = _start_session(db, user_id)
        db.execute("COMMIT")
    except Exception:
        db.execute("ROLLBACK")
        raise
    return token


def sign_in(db, username: str, password: str) -> str:
    """Returns a session token. The error never says whether the username exists."""
    username, now = username.lower(), clock.now()
    # Counted in one step and before the slow check, so many guesses at the same moment cannot slip past the limit.
    db.execute("DELETE FROM failed_logins WHERE at<=?", (clock.plus(now, minutes=-WINDOW_MINUTES),))
    counted = db.execute("INSERT INTO failed_logins SELECT ?,? WHERE (SELECT COUNT(*) FROM failed_logins WHERE username=?)<?",
                         (username, now, username, MAX_FAILURES)).rowcount
    if not counted:
        raise LoginError("TOO_MANY_TRIES")
    row = db.execute("SELECT * FROM logins WHERE username=?", (username,)).fetchone()
    if not password_matches(password, row["password_hash"] if row else NOBODY) or not row:
        if row:
            audit.record(db, row["user_id"], "SIGN_IN_FAILED", "WARN")
        raise LoginError("WRONG_LOGIN")
    db.execute("DELETE FROM failed_logins WHERE username=?", (username,))
    audit.record(db, row["user_id"], "SIGNED_IN")
    return _start_session(db, row["user_id"])


def find_session(db, token: str | None) -> dict | None:
    row = db.execute("SELECT s.user_id, s.csrf_token, u.display_name AS name FROM sessions s JOIN users u ON u.id=s.user_id "
                     "WHERE s.token_hash=? AND s.expires_at>?", (_token_hash(token or ""), clock.now())).fetchone()
    return dict(row) if row else None


def sign_out(db, token: str) -> None:
    session = find_session(db, token)
    db.execute("DELETE FROM sessions WHERE token_hash=?", (_token_hash(token),))
    if session:
        audit.record(db, session["user_id"], "SIGNED_OUT")
