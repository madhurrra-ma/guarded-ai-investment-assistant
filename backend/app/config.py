"""Settings. Secrets come from backend/.env, which git ignores."""
import os
from pathlib import Path

from dotenv import load_dotenv

BACKEND = Path(__file__).resolve().parent.parent
load_dotenv(BACKEND / ".env")

DB_PATH = Path(os.getenv("DB_PATH", BACKEND / "data" / "app.db"))
MODEL = os.getenv("MODEL", "qwen3.5:4b")
OLLAMA_HOST = os.getenv("OLLAMA_HOST_URL", "http://127.0.0.1:11434")
USER_ID = "usr_demo"  # the account that setup makes. The first person to sign up takes it over


def approval_key() -> bytes:
    if "APPROVAL_KEY" not in os.environ:
        load_dotenv(BACKEND / ".env")  # setup may have created the key a moment ago
    key = os.getenv("APPROVAL_KEY", "")
    if len(key) < 64:
        raise RuntimeError("APPROVAL_KEY is missing. Run: python -m app.setup")
    return bytes.fromhex(key)
