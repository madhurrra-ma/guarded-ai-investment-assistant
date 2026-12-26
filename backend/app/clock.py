"""Times are UTC text like 2027-01-05T10:00:00Z, so comparing text compares time."""
from datetime import datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))
FORMAT = "%Y-%m-%dT%H:%M:%SZ"


def now() -> str:
    return datetime.now(timezone.utc).strftime(FORMAT)


def plus(at: str, **delta) -> str:
    return (datetime.strptime(at, FORMAT) + timedelta(**delta)).strftime(FORMAT)


def ist_day_start(at: str) -> str:
    """The UTC time of the most recent midnight in India."""
    local = datetime.strptime(at, FORMAT).replace(tzinfo=timezone.utc).astimezone(IST)
    midnight = local.replace(hour=0, minute=0, second=0)
    return midnight.astimezone(timezone.utc).strftime(FORMAT)
