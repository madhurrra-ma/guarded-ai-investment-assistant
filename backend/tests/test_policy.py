import ast
from pathlib import Path

import pytest
from hypothesis import given, strategies as st

from app import clock
from app.policy.policy import evaluate
from tests.conftest import NOW

DETAILS = dict(action="SWITCH", asset="NIFTY50_INDEX", source_asset="LIQUID_FUND", payee_id=None,
               amount_paise=20_000_00, units_sold_micro=100, ungrounded=[])


def grant(capability, **changes):
    return {**dict(capability=capability, action="*", revoked_at=None, expires_at=None), **changes}


def context(**changes):
    return {**dict(now=NOW, permissions=[grant("PREPARE"), grant("EXECUTE")], per_txn_paise=25_000_00,
                   daily_paise=50_000_00, spent_today_paise=0, allowed_assets={"NIFTY50_INDEX", "LIQUID_FUND"},
                   allowed_payees={"pay_1"}, cash_paise=10**8, units_held_micro=100, policy_version=1), **changes}


def failed(details=None, stage="EXECUTE", **ctx):
    result = evaluate({**DETAILS, **(details or {})}, context(**ctx), stage)
    names = [r["id"] for r in result["results"] if not r["passed"]]
    assert (result["decision"] == "BLOCK") == bool(names)
    return names


def test_limits_at_and_over_the_edge():
    assert failed({"amount_paise": 25_000_00}) == []
    assert failed({"amount_paise": 25_000_01}) == ["LIMIT_PER_TXN"]
    assert failed(spent_today_paise=30_000_00) == []
    assert failed(spent_today_paise=30_000_01) == ["LIMIT_DAILY"]


def test_allow_lists():
    transfer = dict(action="TRANSFER", asset="INR", source_asset=None)
    assert failed({"asset": "SMALLCAP_X"}) == failed({"source_asset": "SMALLCAP_X"}) == ["ASSET_ALLOWED"]
    assert failed({**transfer, "payee_id": "pay_1"}) == []
    assert failed({**transfer, "payee_id": "pay_2"}) == failed({**transfer, "payee_id": None}) == ["PAYEE_ALLOWED"]


def test_details_the_user_never_mentioned():
    assert failed({"ungrounded": ["amount"]}) == ["GROUNDED"]


def test_balance():
    assert failed({"units_sold_micro": 101}) == ["BALANCE"]
    assert failed({"action": "BUY"}, cash_paise=20_000_00 - 1) == ["BALANCE"]


@pytest.mark.parametrize("permissions", [
    [], [grant("PREPARE")], [grant("EXPLAIN")], [grant("EXECUTE", expires_at=NOW)],
    [grant("EXECUTE", revoked_at=NOW)], [grant("EXECUTE", action="BUY")]])
def test_execute_needs_its_own_active_permission(permissions):
    assert failed(permissions=permissions) == ["PERM_EXECUTE"]


def test_permission_works_until_it_expires():
    assert failed(permissions=[grant("EXECUTE", expires_at=clock.plus(NOW, seconds=1))]) == []


def test_missing_policy_data_never_allows():
    ctx = context()
    del ctx["per_txn_paise"]
    with pytest.raises(KeyError):
        evaluate(DETAILS, ctx, "EXECUTE")


@given(st.integers(1, 10**12), st.integers(0, 10**10))
def test_nothing_over_a_limit_is_ever_allowed(amount, spent):
    result = evaluate({**DETAILS, "amount_paise": amount}, context(spent_today_paise=spent), "EXECUTE")
    if amount > 25_000_00 or spent + amount > 50_000_00:
        assert result["decision"] == "BLOCK"
    else:
        assert result["decision"] == "ALLOW_WITH_APPROVAL"


def test_the_trusted_code_never_imports_the_model():
    app = Path(__file__).parent.parent / "app"
    for file in [*(app / "policy").glob("*.py"), *(app / "txn").glob("*.py")]:
        for node in ast.walk(ast.parse(file.read_text(encoding="utf-8"))):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else \
                    [node.module or ""] if isinstance(node, ast.ImportFrom) else []
            assert not any(n.startswith(("app.ai", "app.assistant", "ollama")) for n in names), file


def test_day_starts_at_midnight_in_india():
    assert clock.ist_day_start("2027-01-05T18:29:59Z") == "2027-01-04T18:30:00Z"
    assert clock.ist_day_start("2027-01-05T18:30:00Z") == "2027-01-05T18:30:00Z"
