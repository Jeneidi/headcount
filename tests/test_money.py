"""The parts of the harness that decide what money and grades count."""
import json
import subprocess
from types import SimpleNamespace

import pytest

from bench import grade, run
from bench.suites import Suite
from headcount.llm import AnthropicAPI, ClaudeCLI, ModelError
from headcount.log import EventLog


def cli(monkeypatch, *answers):
    left = iter(answers)
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: SimpleNamespace(stdout=json.dumps(next(left))))
    monkeypatch.setattr("time.sleep", lambda s: None)
    return ClaudeCLI("m", tries=2)


def answer(cost, **kw):
    return {"result": "hi", "modelUsage": {"m": {"costUSD": cost}},
            "usage": {"input_tokens": 1, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0, "output_tokens": 1}, **kw}


def test_a_failed_try_is_paid_for(monkeypatch):
    assert cli(monkeypatch, answer(0.25, is_error=True), answer(0.5))("s", "p").cost == 0.75
    with pytest.raises(ModelError) as e:
        cli(monkeypatch, answer(0.25, is_error=True), answer(0.5, is_error=True))("s", "p")
    assert e.value.cost == 0.75


@pytest.mark.parametrize("reason,ok", [("end_turn", True), ("max_tokens", False)])
def test_a_reply_cut_off_at_the_limit_is_not_accepted(reason, ok):
    m = SimpleNamespace(content=[SimpleNamespace(type="text", text="x")], stop_reason=reason, usage=SimpleNamespace(input_tokens=1, output_tokens=1))
    class Stream:
        def __enter__(self): return SimpleNamespace(get_final_message=lambda: m)
        def __exit__(self, *a): return False
    api = AnthropicAPI.__new__(AnthropicAPI)
    api.name, api.max_tokens, api.price = "m", 9, (1.0, 1.0)
    api.client = SimpleNamespace(messages=SimpleNamespace(stream=lambda **k: Stream()))
    if ok:
        assert api("s", "p").text == "x"
    else:
        with pytest.raises(ModelError) as e:
            api("s", "p")
        assert e.value.cost == 2.0


def test_solo_gets_exactly_what_the_team_spent(tmp_path):
    for name in ("baxbench", "fresh"):
        suite = Suite(name)
        suite.runs = tmp_path / name
        EventLog(suite.runs / suite.lead / "Login/1.jsonl").note("shipped", files={}, spent=0.031)
        assert run.budget_for(suite, "solo", "Login", 1) == 0.031 and run.budget_for(suite, suite.lead, "Login", 1) == run.CAP


def test_the_first_draft_is_the_first_answer_without_its_tests():
    said = [{"type": "start"}, {"type": "reply", "text": '<file path="app.py">\n1\n</file><file path="test_app.py">\nt\n</file>'}, {"type": "reply", "text": '<file path="app.py">\n2\n</file>'}]
    assert grade.first_draft(said) == {"app.py": "1\n"}


def test_only_docker_trouble_is_graded_again():
    assert grade.docker_failed("x\ncould not start container") and grade.docker_failed("UnixHTTPConnectionPool: Read timed out")
    assert not grade.docker_failed("No such container: the app never started")
