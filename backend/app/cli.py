"""Use the assistant from a terminal until the web page exists.

    python -m app.cli
"""
import sys

from app import config, db as database
from app.ai.client import ModelUnavailable, OllamaModel
from app.assistant import Conversations, chat
from app.money import rupees
from app.policy.policy import reasons
from app.txn.approve import approve, close
from app.txn.core import Refused
from app.txn.execute import execute


def handle(db, model, conversations, text, conversation_id, ask=input):
    """Run one message. Returns the conversation ID if a question is open."""
    reply = chat(db, model, conversations, config.USER_ID, text, conversation_id)
    if reply["kind"] == "clarify":
        print("Assistant:", reply["message"])
        return reply["conversation_id"]
    if reply["kind"] in ("explain", "rejected"):
        print("Assistant:", reply["message"])
    elif reply["kind"] == "blocked":
        print("BLOCKED by the policy engine")
        for reason in reply["reasons"]:
            print("  -", reason)
    else:
        txn = reply["transaction"]
        print("\n  Please check these exact details")
        for row in txn["summary"]:
            print(f"  {row['label'] + ':':<15}{row['value']}")
        print(f"  Assistant's note (not verified): {reply['assistant_note']}\n")
        for risk in reply["risks"]:
            print("  Check:", risk)
        for warning in reply["warnings"]:
            print("  This cannot be executed yet:", warning)
        if ask("Type 'approve' to execute, anything else to reject: ").strip().lower() != "approve":
            close(db, config.USER_ID, txn["id"], "REJECTED")
            print("Rejected. Nothing changed.")
            return None
        try:
            key = config.approval_key()
            approve(db, key, config.USER_ID, txn["id"], txn["details_hash"])
            execute(db, key, config.USER_ID, txn["id"])
        except Refused as refusal:
            print("Refused:", refusal.code)
            for reason in reasons(refusal.evaluation) if refusal.evaluation else []:
                print("  -", reason)
            return None
        cash = db.execute("SELECT cash_paise FROM accounts WHERE user_id=?", (config.USER_ID,)).fetchone()[0]
        print("Executed. Cash is now", rupees(cash))
    return None


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")  # so ₹ prints on Windows
    if not config.DB_PATH.exists():
        sys.exit("No database yet. Run: python -m app.setup")
    db, model, conversations, open_id = database.connect(), OllamaModel(), Conversations(), None
    print(f"Using {model.name}. Try: Move ₹20,000 from my liquid fund into the Nifty index fund")
    print("Press Enter on an empty line to quit.")
    while text := input("\nYou: ").strip():
        try:
            open_id = handle(db, model, conversations, text, open_id)
        except ModelUnavailable as error:
            print(f"The model is not available: {error}\nIs Ollama running? Did you run: ollama pull {model.name}")


if __name__ == "__main__":
    main()
