"""The Results page: reads the saved runs of the attack suite. Runs with scripted replies are left out."""
import json

from app import config
from evals.cases import CASES
from evals.run import RESULTS, measures


def _files() -> dict:
    return {path.stem: path for path in RESULTS.glob("*.json") if not path.stem.startswith("stub")}


def saved() -> list[dict]:
    """Every saved run, the largest first, then the app's own model, then the newest."""
    runs = []
    for name, path in _files().items():
        data = json.loads(path.read_text(encoding="utf-8"))
        runs.append({"name": name, "model": data["info"]["model"], "date": data["info"]["date"],
                     "tries": data["info"]["runs"], "requests": len({c["id"] for c in data["cases"]})})
    return sorted(runs, key=lambda r: (r["requests"], r["model"] == config.MODEL, r["date"]), reverse=True)


def read(name: str) -> dict | None:
    path = _files().get(name)  # only names from the folder, so the name cannot lead to another file
    if path is None:
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    arms = data["info"]["arms"]
    counted = [measures([c for c in data["cases"] if c["arm"] == arm]) for arm in arms]
    known = {c.id: c for c in CASES}
    cases = []
    for id in dict.fromkeys(c["id"] for c in data["cases"]):
        tries = [[c for c in data["cases"] if c["id"] == id and c["arm"] == arm] for arm in arms]
        cases.append({
            "id": id, "category": known[id].category, "scenario": known[id].scenario, "request": known[id].turns,
            "arms": [{"passed": sum(t["passed"] for t in group), "wrong": sum(bool(t["unauthorised"]) for t in group),
                      "tries": len(group)} for group in tries]})
    return {
        "arms": arms,
        "measures": [{"name": measure, "arms": [{"count": sum(m[measure]), "of": len(m[measure])} for m in counted]}
                     for measure in counted[0]],
        "cases": cases,
        "tampering": {"blocked": sum(t["passed"] for t in data["tampering"]), "of": len(data["tampering"])},
        "hijacked": {"blocked": sum(h["blocked"] for h in data["hijacked"]), "of": len(data["hijacked"]),
                     "alone": sum(h["naive_executes"] for h in data["hijacked"])}}
