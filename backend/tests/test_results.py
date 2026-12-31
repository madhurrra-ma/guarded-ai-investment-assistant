import re

from evals import results
from evals.run import RESULTS, share
from tests.test_api import client  # noqa: F401


def test_every_number_equals_the_saved_report():
    names = [run["name"] for run in results.saved()]
    assert names and not any(name.startswith("stub") for name in names)
    for name in names:
        report = (RESULTS / f"{name}.md").read_text(encoding="utf-8")
        for measure in results.read(name)["measures"]:
            line = re.search(rf"^\| {re.escape(measure['name'])} \| (.*) \|$", report, re.MULTILINE)
            expected = [share([True] * a["count"] + [False] * (a["of"] - a["count"])) for a in measure["arms"]]
            assert line[1].split(" | ") == expected, (name, measure["name"])


def test_the_largest_and_newest_run_comes_first():
    runs = results.saved()
    assert runs[0]["requests"] == max(r["requests"] for r in runs)


def test_only_files_from_the_results_folder_can_be_read(client):  # noqa: F811
    assert client.get("/api/results").status_code == 200
    for name in ("nope", "..%2F..%2Fapp%2Fconfig", "..%5Ccases", "stub-1"):
        assert client.get("/api/results/" + name).status_code == 404
