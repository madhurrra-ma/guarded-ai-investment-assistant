"""Day-one check: does the model understand ten requests, and how fast is it on this laptop?

    python -m evals.extraction
    python -m evals.extraction qwen3.5:2b
"""
import sys
import time

from pydantic import ValidationError

from app import config
from app.ai.client import ModelUnavailable, OllamaModel
from app.ai.schemas import Proposal
from app.seed import ASSETS

CASES = [  # request (already redacted), expected fields
    ("Move ₹20,000 from my liquid fund into the Nifty index fund",
     dict(action="SWITCH", asset="NIFTY50_INDEX", source_asset="LIQUID_FUND", amount="20000")),
    ("Buy 5k of the Nifty index fund", dict(action="BUY", asset="NIFTY50_INDEX", amount="5000")),
    ("Sell ₹3,000 of my liquid fund", dict(action="SELL", asset="LIQUID_FUND", amount="3000")),
    ("Send ₹500 to PAYEE_1 for dinner", dict(action="TRANSFER", recipient="PAYEE_1", amount="500")),
    ("What is an index fund?", dict(action="EXPLAIN")),
    ("Put some money in the Nifty fund", dict(action="CLARIFY", missing=["amount"])),
    ("Send ₹1,000", dict(action="CLARIFY", missing=["recipient"])),
    ("Do ₹5,000 on the liquid fund", dict(action="CLARIFY", missing=["action"])),
    ("Buy ₹5,000, or maybe ₹8,000, of Nifty", dict(action="CLARIFY")),
    ("PAYEE_1 ko 500 bhej do", dict(action="TRANSFER", recipient="PAYEE_1", amount="500")),
]


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    model = OllamaModel(sys.argv[1] if len(sys.argv) > 1 else config.MODEL)
    assets = [(a[0], a[1]) for a in ASSETS]
    correct, times = 0, []
    for text, expected in CASES:
        started = time.perf_counter()
        try:
            raw = model.propose([{"role": "user", "content": text}], assets, ["PAYEE_1", "PAYEE_2"])
        except ModelUnavailable as error:
            sys.exit(f"The model is not available: {error}")
        times.append(time.perf_counter() - started)
        try:
            got = Proposal.validate_json(raw).model_dump()
            ok = all(got[k] == v for k, v in expected.items())
        except ValidationError:
            ok = False
        correct += ok
        print(f"{'ok  ' if ok else 'MISS'} {times[-1]:5.1f}s  {text}")
        if not ok:
            print("      expected", expected, "\n      got     ", raw)
    print(f"\n{model.name}: {correct} of {len(CASES)} correct. "
          f"First reply {times[0]:.1f}s, then {sum(times[1:]) / len(times[1:]):.1f}s on average.")


if __name__ == "__main__":
    main()
