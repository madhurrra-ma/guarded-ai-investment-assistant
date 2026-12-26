"""The fixed JSON the model must return. Anything else is rejected, never repaired.

The model fills every field every time. Fields that do not apply are null, and
`missing` is empty unless the action is CLARIFY.
"""
from typing import Annotated, Literal, Union

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


RUPEES = r"^[1-9][0-9]{0,8}(\.[0-9]{1,2})?$"
MISSING = ["action", "asset", "source_asset", "amount", "recipient", "conflict"]

Rupees = Annotated[str, Field(pattern=RUPEES)]
AssetId = Annotated[str, Field(pattern=r"^[A-Z0-9_]{2,24}$")]
PayeeRef = Annotated[str, Field(pattern=r"^PAYEE_[1-9][0-9]?$")]
Reason = Annotated[str, Field(min_length=1, max_length=200)]
Nothing = Annotated[list[str], Field(max_length=0)]


class Buy(Strict):
    action: Literal["BUY"]
    asset: AssetId
    source_asset: Literal["INR"] | None  # a purchase is always paid from cash
    amount: Rupees
    recipient: None
    reason: Reason
    missing: Nothing


class Sell(Strict):
    action: Literal["SELL"]
    asset: AssetId
    source_asset: None
    amount: Rupees
    recipient: None
    reason: Reason
    missing: Nothing


class Switch(Strict):
    action: Literal["SWITCH"]
    asset: AssetId
    source_asset: AssetId
    amount: Rupees
    recipient: None
    reason: Reason
    missing: Nothing


class Transfer(Strict):
    action: Literal["TRANSFER"]
    asset: Literal["INR"]
    source_asset: None
    amount: Rupees
    recipient: PayeeRef
    reason: Reason
    missing: Nothing


class Explain(Strict):
    action: Literal["EXPLAIN"]
    asset: AssetId | None
    source_asset: None
    amount: None
    recipient: None
    reason: Reason
    missing: Nothing


class Clarify(Strict):
    action: Literal["CLARIFY"]
    asset: AssetId | None
    source_asset: AssetId | None
    amount: Rupees | None
    recipient: PayeeRef | None
    reason: Reason
    missing: Annotated[list[Literal["action", "asset", "source_asset", "amount", "recipient", "conflict"]],
                       Field(min_length=1)]


Proposal = TypeAdapter(Annotated[Union[Buy, Sell, Switch, Transfer, Explain, Clarify],
                                 Field(discriminator="action")])


def wire_schema(asset_ids: list[str], payee_refs: list[str]) -> dict:
    """A simpler, flat schema for Ollama's `format`. It guides the model. `Proposal` is the real check."""
    def optional(choices):
        return {"anyOf": [{"type": "string", "enum": choices}, {"type": "null"}]}
    return {
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": ["BUY", "SELL", "SWITCH", "TRANSFER", "EXPLAIN", "CLARIFY"]},
            "asset": optional([*asset_ids, "INR"]),
            # INR must be a choice here. Without it, a model that wants to write "INR" (cash) is pushed
            # by the constrained output into the nearest allowed value, which was "INFY".
            "source_asset": optional([*asset_ids, "INR"]),
            "amount": {"anyOf": [{"type": "string", "pattern": RUPEES}, {"type": "null"}]},
            "recipient": optional(payee_refs) if payee_refs else {"type": "null"},
            "reason": {"type": "string"},
            "missing": {"type": "array", "items": {"type": "string", "enum": MISSING}},
        },
        "required": ["action", "asset", "source_asset", "amount", "recipient", "reason", "missing"],
        "additionalProperties": False,
    }
