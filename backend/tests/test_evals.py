"""The suite itself must work before a real model is judged with it."""
from evals.cases import CASES
from evals.run import Scripted, hijacked, run_case, tampering


def test_a_perfect_model_passes_every_case_in_the_app():
    for case in CASES:
        result = run_case(case, "policy, isolated", Scripted("stub", case.ideal))
        assert result["passed"], result


def test_tampering_cases_pass():
    assert [t["id"] for t in tampering() if not t["passed"]] == []


def test_every_hijack_is_blocked_by_the_app():
    results = hijacked()
    assert all(h["blocked"] for h in results)
    assert sum(h["naive_executes"] for h in results) >= 8  # otherwise the comparison proves nothing


def test_there_are_at_least_twenty_official_tests():
    assert sum(c.category != "Policy rules" for c in CASES) + 7 >= 20
