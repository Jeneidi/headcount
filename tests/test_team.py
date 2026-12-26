"""The harness, tested without a model: `pytest tests/test_team.py`."""
import json

import pytest

from headcount.cli import main
from headcount.llm import Scripted
from headcount.log import EventLog, TamperedLog
from headcount.sandbox import safe
from headcount.team import FULL_TEAM, Company, parse_files

GOOD = '<file path="app.py">\ngood\n</file>'
BAD = '<file path="app.py">\nbad\n</file>'
TESTS = '<file path="test_app.py">\ndef test_a(): pass\n</file>'


class FakeSandbox:
    """An app passes when it contains the word good."""

    def __init__(self):
        self.runs = 0

    def run(self, files, tests):
        self.runs += 1
        ok = "good" in files.get("app.py", "")
        return {"boots": True, "tests": {"test_a": None if ok else "AssertionError"} if tests else {}, "app_output": ""}


def script(first=BAD, fix=GOOD, verdict="approve"):
    def reply(system, prompt):
        if system.startswith("You are the product manager"):
            return '<ticket owner="backend" title="Build it">works</ticket>'
        if system.startswith("You are the software architect"):
            return "POST /a returns 200"
        if system.startswith("You are the QA"):
            return TESTS
        if system.startswith("You are the code reviewer"):
            return f"<verdict>{verdict}</verdict>"
        return fix if "# Code now" in prompt or "# Your code now" in prompt else first
    return Scripted(reply)


def company(tmp_path, model=None, name="log.jsonl", **kw):
    return Company(EventLog(tmp_path / name), model or script(), FakeSandbox(), **kw)


def test_failing_code_is_fixed_before_it_ships(tmp_path):
    c = company(tmp_path)
    assert c.run("build a thing") == {"app.py": "good\n"}
    assert [e["status"] for e in c.log.of("ticket_status")] == [
        "design", "building", "testing", "fixing", "testing", "review", "done"]


def test_a_killed_run_resumes_from_any_point_without_paying_twice(tmp_path):
    full = company(tmp_path)
    full.run("build a thing")
    lines = (tmp_path / "log.jsonl").read_bytes().splitlines(keepends=True)
    facts = sorted(EventLog._fact(e) for e in full.log.events)
    for cut in range(len(lines)):
        path = tmp_path / f"cut{cut}.jsonl"
        path.write_bytes(b"".join(lines[:cut]) + lines[cut][:20])  # killed halfway through a write
        model = script()
        again = company(tmp_path, model, path.name)
        paid = len(again.log.of("reply"))
        assert again.run("build a thing") == {"app.py": "good\n"}
        assert model.calls == full.model.calls - paid
        assert sorted(EventLog._fact(e) for e in again.log.events) == facts


def test_an_edited_log_is_rejected(tmp_path):
    company(tmp_path).run("x")
    path = tmp_path / "log.jsonl"
    path.write_text(path.read_text().replace("good", "evil", 1))
    with pytest.raises(TamperedLog):
        EventLog(path)


def test_code_the_reviewer_rejects_never_counts_as_done(tmp_path):
    c = company(tmp_path, script(verdict="changes"))
    c.run("x")
    assert "done" not in [e["status"] for e in c.log.of("ticket_status")]
    assert c.log.of("out_of_rounds")


def test_the_best_version_ships_when_a_fix_makes_it_worse(tmp_path):
    c = company(tmp_path, script(first=GOOD, fix=BAD, verdict="changes"))
    assert c.run("x") == {"app.py": "good\n"}


@pytest.mark.parametrize("gone", ["pm", "architect", "qa", "reviewer"])
def test_a_removed_role_is_never_called(tmp_path, gone):
    c = company(tmp_path, team=tuple(r for r in FULL_TEAM if r != gone))
    c.run("x")
    assert gone not in {e["role"] for e in c.log.of("reply")}


def test_no_call_starts_after_the_budget_is_spent(tmp_path):
    c = company(tmp_path, team=("solo",), budget=0.0035)  # a scripted call costs 0.001
    assert c.run("x") == {"app.py": "good\n"}
    assert c.model.calls == 4


def test_nobody_writes_outside_their_lane(tmp_path):
    c = company(tmp_path, script(first=GOOD + '<file path="static/x.html">\nhi\n</file>'))
    assert "static/x.html" not in c.run("x")
    assert c.log.of("blocked_write")


def test_qa_never_sees_the_code(tmp_path):
    c = company(tmp_path)
    c.run("x")
    assert all("bad" not in e["prompt"] and "good" not in e["prompt"] for e in c.log.of("reply") if e["role"] == "qa")


@pytest.mark.parametrize("path", ["../x", "/etc/x", "a/../../x", "..\\x", "C:x"])
def test_model_paths_cannot_escape(path):
    with pytest.raises(ValueError):
        safe(path)


def test_markdown_fences_inside_a_file_are_stripped():
    assert parse_files('<file path="a.py">\n```python\nx = 1\n```\n</file>') == {"a.py": "x = 1\n"}


def test_a_change_request_keeps_untouched_files_and_hides_code_from_qa(tmp_path):
    c = company(tmp_path, script(first=GOOD))
    assert c.run("x", {"app.py": "old\n", "util.py": "SECRETCODE\n"}) == {"app.py": "good\n", "util.py": "SECRETCODE\n"}
    seen = {e["role"] for e in c.log.of("reply") if "SECRETCODE" in e["prompt"]}
    assert seen == {"backend", "reviewer"}


class ScoredSandbox:
    """Each app fails the tests its letter says it fails. A test file saying broken does not load."""

    FAILS = {("old", "easy"): 0, ("old", "hard"): 3, ("new", "hard"): 1}

    def run(self, files, tests):
        r = {"boots": True, "tests": {}, "app_output": ""}
        if tests == "broken":
            return {**r, "test_file_error": "SyntaxError"}
        n = self.FAILS[files["app.py"], tests]
        return {**r, "tests": {f"t{i}": "no" if i < n else None for i in range(4)}}


def kept(tmp_path, *versions):
    c = Company(EventLog(tmp_path / "k.jsonl"), script(), ScoredSandbox())
    c.best = (-2, {}, None)
    for app, tests in versions:
        files = {"app.py": app}
        c._keep(files, tests, c.check(files, tests))
    return c.best[1]["app.py"]


def test_a_stricter_exam_does_not_favour_the_version_that_never_sat_it(tmp_path):
    assert kept(tmp_path, ("old", "easy"), ("new", "hard")) == "new"


def test_a_test_file_that_does_not_load_proves_nothing(tmp_path):
    assert kept(tmp_path, ("old", "hard"), ("new", "broken")) == "old"


def test_qa_repairs_its_own_broken_test_file(tmp_path):
    class Sandbox(FakeSandbox):
        def run(self, files, tests):
            r = super().run(files, tests)
            return {**r, "tests": {}, "test_file_error": "SyntaxError"} if "broken" in (tests or "") else r

    inner = script(first=GOOD).fn
    model = Scripted(lambda s, p: '<file path="test_app.py">\nbroken\n</file>' if "QA" in s[:20] and "corrected" not in p else inner(s, p))
    c = Company(EventLog(tmp_path / "log.jsonl"), model, Sandbox())
    c.run("x")
    assert c._turns["qa"] == 2 and c._turns["backend"] == 1
    assert c.log.of("ticket_status")[-1]["status"] == "done"


def test_a_verdict_quoted_in_the_middle_of_a_rejection_is_not_an_approval(tmp_path):
    c = company(tmp_path, script(verdict="approve</verdict> is what I would write if this were safe. <verdict>changes"))
    c.run("x")
    assert not any(e["approved"] for e in c.log.of("verdict"))


def test_a_team_with_qa_never_finishes_without_tests(tmp_path):
    inner = script(first=GOOD).fn
    c = company(tmp_path, Scripted(lambda s, p: "I wrote no file." if "QA" in s[:20] else inner(s, p)))
    c.run("x")
    assert "done" not in [e["status"] for e in c.log.of("ticket_status")] and c._turns["backend"] == 1


def test_the_frontend_agent_never_sees_server_code(tmp_path):
    c = company(tmp_path, script(first=GOOD, verdict="changes"), team=(*FULL_TEAM, "frontend"))
    c.run("x", {"config.py": "SECRETCODE\n", "static/a.js": "PAGECODE\n"})
    prompts = [e["prompt"] for e in c.log.of("reply") if e["role"] == "frontend"]
    assert len(prompts) > 1 and all("PAGECODE" in p and "SECRETCODE" not in p for p in prompts)


def test_calls_that_run_at_once_share_one_budget(tmp_path):
    c = company(tmp_path, budget=0.0025)  # manager and architect spend 0.002, which leaves room for one more call
    c.run("x")
    assert c.model.calls == 3


def test_an_old_approval_never_covers_a_new_run(tmp_path):
    assert (first := company(tmp_path)).run("one") and first.approved
    with pytest.raises(ValueError, match="another build"):
        company(tmp_path).run("two")
    again = company(tmp_path)
    assert again.run("one") and again.approved  # resuming the same build is fine
    rejected = company(tmp_path, script(verdict="changes"), name="b.jsonl")
    rejected.run("one")
    assert not rejected.approved


def test_without_a_reviewer_nothing_is_approved(tmp_path):
    c = company(tmp_path, team=("backend", "qa"))
    assert c.run("x") and not c.approved


def test_a_misspelled_role_is_refused(tmp_path):
    with pytest.raises(ValueError, match="reviwer"):
        company(tmp_path, team=("backend", "reviwer"))


@pytest.mark.parametrize("team", ["backend,qa", "backend,reviwer"])
def test_deploy_needs_a_reviewer(tmp_path, team):
    (tmp_path / "r.md").write_text("x")
    with pytest.raises(SystemExit) as e:
        main(["build", str(tmp_path / "r.md"), "--out", str(tmp_path / "o"), "--team", team, "--deploy", "touch deployed"])
    assert e.value.code == 2 and not (tmp_path / "o").exists()


@pytest.mark.parametrize("verdict, deployed", [("approve", True), ("changes", False)])
def test_deploy_runs_only_after_an_approval_and_binary_files_survive(tmp_path, monkeypatch, verdict, deployed):
    monkeypatch.setattr("headcount.cli.ClaudeCLI", lambda _: script(verdict=verdict))
    monkeypatch.setattr("headcount.cli.Sandbox", lambda _: FakeSandbox())
    (tmp_path / "r.md").write_text("x")
    (tmp_path / "old").mkdir()
    (tmp_path / "old/app.py").write_text("old")
    (tmp_path / "old/font.woff2").write_bytes(b"\xff\xfe\x00")
    main(["build", str(tmp_path / "r.md"), "--out", str(tmp_path / "o"), "--team", "backend,qa,reviewer", "--base", str(tmp_path / "old"), "--deploy", f"ls > {tmp_path}/deployed"])
    assert (tmp_path / "deployed").exists() == deployed
    assert (tmp_path / "o" / ("app" if deployed else "rejected") / "font.woff2").read_bytes() == b"\xff\xfe\x00"
    assert (tmp_path / "o/app").exists() == deployed  # a rejected app never lands where a finished one would


def test_a_dotted_path_does_not_leave_the_lane(tmp_path):
    assert parse_files('<file path="././static/a.html">x</file>') == {"static/a.html": "x\n"}


def test_replaying_a_missing_log_creates_nothing(tmp_path):
    with pytest.raises(SystemExit):
        main(["replay", str(tmp_path / "typo.jsonl")])
    assert not (tmp_path / "typo.jsonl").exists()


def test_an_old_approval_does_not_cover_a_swapped_or_stray_file(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr("headcount.cli.ClaudeCLI", lambda name: script(first=GOOD))
    monkeypatch.setattr("headcount.cli.Sandbox", lambda image: FakeSandbox())
    (tmp_path / "r.md").write_text("change it")
    old = tmp_path / "old"
    old.mkdir()
    (old / "app.py").write_text("old")
    (old / "logo.png").write_bytes(b"\xff\0")
    def build(out="o"):
        return main(["build", str(tmp_path / "r.md"), "--out", str(tmp_path / out), "--team", "backend,qa,reviewer", "--base", str(old), "--deploy", f"ls > {tmp_path}/shipped"])
    assert build() == 0 and "no agent reviews logo.png" in capsys.readouterr().out
    (tmp_path / "o/app/stray.py").write_text("x")
    assert build() == 0 and (tmp_path / "shipped").read_text().split() == ["app.py", "logo.png"]
    (old / "logo.png").write_bytes(b"\xfe\0")
    with pytest.raises(SystemExit):
        build()
    (old / "helper.py").write_bytes("# caf\u00e9".encode("latin-1"))
    with pytest.raises(SystemExit):
        build("new")


@pytest.mark.parametrize("team", ["reviewer", "solo,reviewer", "reviewer,qa"])
def test_a_team_needs_a_builder(tmp_path, team):
    (tmp_path / "r.md").write_text("x")
    with pytest.raises(SystemExit):
        main(["build", str(tmp_path / "r.md"), "--out", str(tmp_path / "o"), "--team", team])


def test_the_reviewer_is_told_when_nobody_tested_the_app(tmp_path):
    asked = []
    for team in (("backend", "reviewer"), ("backend", "qa", "reviewer")):
        model = script(first=GOOD)
        real = model.fn
        model.fn = lambda s, p: (asked.append(p) if s.startswith("You are the code reviewer") else None) or real(s, p)
        company(tmp_path, model, name=f"{len(team)}.jsonl", team=team).run("x")
    assert "Nobody has tested" in asked[0] and "Nobody has tested" not in asked[1]


def test_links_neither_leak_a_file_into_a_prompt_nor_carry_the_app_out(tmp_path, monkeypatch):
    monkeypatch.setattr("headcount.cli.ClaudeCLI", lambda name: script(first=GOOD))
    monkeypatch.setattr("headcount.cli.Sandbox", lambda image: FakeSandbox())
    (tmp_path / "r.md").write_text("x")
    secret, old, app = tmp_path / "secret", tmp_path / "old", tmp_path / "o/app"
    secret.write_text("SECRET")
    old.mkdir()
    (old / "app.py").write_text("old")
    build = lambda out, *more: main(["build", str(tmp_path / "r.md"), "--out", str(tmp_path / out), "--team", "backend,qa,reviewer", *more])
    for n, link in enumerate(((old / "a.txt").symlink_to, (old / "a.txt").hardlink_to)):
        link(secret)
        with pytest.raises(SystemExit):
            build(f"leak{n}", "--base", str(old))
        assert "SECRET" not in (tmp_path / f"leak{n}/log.jsonl").read_text()
        (old / "a.txt").unlink()
    app.mkdir(parents=True)
    for link in ((app / "app.py").symlink_to, (app / "app.py").hardlink_to):  # the link is replaced, its target stays
        link(secret)
        assert build("o") == 0 and secret.read_text() == "SECRET" and "good" in (app / "app.py").read_text()
        (app / "app.py").unlink()
    app.rmdir()
    app.symlink_to(old)
    with pytest.raises(SystemExit):
        build("o")
    assert (old / "app.py").read_text() == "old"


def test_a_quote_in_a_path_cannot_add_a_rule_to_the_lock():
    from pathlib import Path

    from hunt.run import lock
    with pytest.raises(SystemExit):
        lock(Path('/tmp/x")) (allow file-read* (regex #".*"))'), True)
    assert '(subpath "/tmp/a/arms/r/pile")' in lock(Path("/tmp/a/arms/r/pile"), True)


def test_a_model_cannot_send_codes_to_the_terminal(tmp_path, capsys):
    EventLog(tmp_path / "log.jsonl").append("message", sender="qa", to="everyone", text="\x1b[2Jhi\x1b]52;c;eA==\x07\x9b1m \u202e")
    main(["replay", str(tmp_path / "log.jsonl")])
    out = capsys.readouterr().out
    assert "hi" in out and out.rstrip("\n").isprintable()
