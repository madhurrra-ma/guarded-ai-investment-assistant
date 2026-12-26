"""Create the signing key and a fresh database.

    python -m app.setup            start over with new demo data
    python -m app.setup --renew    keep the data, allow executing for another hour
"""
import secrets
import sys

from app import config, db, seed, settings


def renew() -> None:
    connection = db.connect()
    db.add_new_tables(connection)
    settings.renew_execute(connection, config.USER_ID)
    connection.close()
    print("You can execute transactions for one more hour.")


def main() -> None:
    env = config.BACKEND / ".env"
    text = env.read_text(encoding="utf-8") if env.exists() else ""
    if "APPROVAL_KEY=" not in text:
        env.write_text(text + f"APPROVAL_KEY={secrets.token_hex(32)}\n", encoding="utf-8")
        print("Created a signing key in .env")
    config.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    config.DB_PATH.unlink(missing_ok=True)
    connection = db.connect()
    db.create_tables(connection)
    seed.seed(connection, config.USER_ID)
    connection.close()
    print(f"Fresh database at {config.DB_PATH}")
    print("The EXECUTE permission lasts one hour. Renew it on the Settings page.")


if __name__ == "__main__":
    renew() if "--renew" in sys.argv else main()
