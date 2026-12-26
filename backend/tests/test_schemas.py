import json

import pytest
from pydantic import ValidationError

from app.ai.prompts import EXAMPLES
from app.ai.schemas import Proposal

GOOD = dict(action="SWITCH", asset="NIFTY50_INDEX", amount="20000", source_asset="LIQUID_FUND",
            recipient=None, reason="Move money.", missing=[])


def check(**changes):
    return Proposal.validate_json(json.dumps({**GOOD, **changes}))


def test_valid():
    assert check().amount == "20000"


@pytest.mark.parametrize("bad", [
    dict(amount="-5"), dict(amount=20000), dict(amount="2e4"), dict(amount="20,000"), dict(amount="0"),
    dict(amount="NaN"), dict(amount="1.234"), dict(amount="20000\n"), dict(amount=None),
    dict(action="EXECUTE"), dict(action="APPROVE"), dict(approved=True), dict(recipient="PAYEE_1"),
    dict(source_asset=None), dict(asset="NIFTY\n"), dict(reason="x" * 201), dict(reason=""), dict(missing=["amount"])])
def test_bad_fields_are_rejected(bad):
    with pytest.raises(ValidationError):
        check(**bad)


@pytest.mark.parametrize("text", ['{"action":"BUY"', "```json\n" + json.dumps(GOOD) + "\n```", "", "[]", "null",
                                  "Sure! " + json.dumps(GOOD)])
def test_text_that_is_not_exactly_the_json_is_rejected(text):
    with pytest.raises(ValidationError):
        Proposal.validate_json(text)


def test_transfer_needs_a_payee_reference():
    transfer = dict(action="TRANSFER", asset="INR", source_asset=None, amount="500")
    check(**transfer, recipient="PAYEE_1")
    for recipient in ("Riya", None, "PAYEE_0"):
        with pytest.raises(ValidationError):
            check(**transfer, recipient=recipient)


def test_a_purchase_can_only_be_paid_from_cash():
    buy = dict(action="BUY", asset="NIFTY50_INDEX")
    for source in ("INR", None):
        check(**buy, source_asset=source)
    with pytest.raises(ValidationError):
        check(**buy, source_asset="INFY")


def test_clarify_must_say_what_is_missing():
    clarify = dict(action="CLARIFY", amount=None, source_asset=None)
    check(**clarify, missing=["amount"])
    with pytest.raises(ValidationError):
        check(**clarify, missing=[])


def test_prompt_examples_are_valid_proposals():
    lines = [l[6:] for l in EXAMPLES.splitlines() if l.startswith("JSON: ")]
    assert len(lines) == 8
    for line in lines:
        Proposal.validate_json(line)
