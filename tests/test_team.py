"""The harness, tested without a model: `pytest tests/test_team.py`."""
import json

import pytest

from headcount.cli import main
from headcount.llm import Scripted
from headcount.log import EventLog, TamperedLog
from headcount.sandbox import safe
from headcount.team import FULL_TEAM, PROOF_TEAM, SAMPLER, Company, parse_files, proven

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
    main(["build", str(tmp_path / "r.md"), "--out", str(tmp_path / "o"), "--team", "backend,qa,reviewer", "--base", str(tmp_path / "old"), "--deploy", "touch deployed"])
    assert (tmp_path / "o/app/deployed").exists() == deployed
    assert (tmp_path / "o/app/font.woff2").read_bytes() == b"\xff\xfe\x00"


def test_a_dotted_path_does_not_leave_the_lane(tmp_path):
    assert parse_files('<file path="././static/a.html">x</file>') == {"static/a.html": "x\n"}


def test_replaying_a_missing_log_creates_nothing(tmp_path):
    with pytest.raises(SystemExit):
        main(["replay", str(tmp_path / "typo.jsonl")])
    assert not (tmp_path / "typo.jsonl").exists()


# --- the second team ---

REQ = "POST /items stores a name and returns 201.\nThe name must not be empty."
EXAM = '''<file path="test_app.py">
from client import call

def test_store():
    """POST /items stores a name and returns 201."""
    assert 1

def test_made_up():
    """Names must have at least eight characters."""
    assert 1

def probe_short():
    return 1
</file>'''


class Exam:
    """Each app is one word, and the word decides what the sandbox reports."""

    def __init__(self, results):
        self.results, self.seen = results, []

    def run(self, files, tests):
        self.seen.append((files["app.py"].strip(), tests))
        r = self.results[files["app.py"].strip()]
        names = [n for n in ("test_store", "test_attack") if n in (tests or "")]
        return {"boots": True, "app_output": "", "tests": {n: r.get(n) for n in names},
                "said": {"probe_short": r["said"]} if "probe_short" in (tests or "") else {}}


def proof(tmp_path, results, says):
    def reply(system, prompt):
        for start, text in says.items():
            if system.startswith(start):
                return text(prompt) if callable(text) else text
        raise AssertionError(system[:60])
    box, model = Exam(results), Scripted(reply)
    return Company(EventLog(tmp_path / "p.jsonl"), model, box, PROOF_TEAM), box, model


def app(word):
    return f'<file path="app.py">\n{word}\n</file>'


SAYS = {"You are the backend developer": app("strict"), "You are a backend developer": app("plain"), "You are the QA tester": EXAM,
        "You are the code reviewer": "<verdict>approve</verdict>"}


def test_a_test_without_a_real_quote_is_deleted():
    kept, dropped = proven(parse_files(EXAM)["test_app.py"], REQ)
    assert dropped == ["test_made_up"] and "test_store" in kept and "probe_short" in kept


def test_agreement_costs_four_calls_and_no_ruling(tmp_path):
    c, _, model = proof(tmp_path, {"strict": {"said": "201"}, "plain": {"said": "201"}}, SAYS)
    assert c.run(REQ) == {"app.py": "strict\n"} and c.approved and model.calls == 4


def test_a_disagreement_is_ruled_on_and_the_right_app_ships(tmp_path):
    says = {**SAYS, "You are the software architect": '<ruling name="probe_short" right="B">the request gives no minimum</ruling>'}
    c, _, model = proof(tmp_path, {"strict": {"said": "400"}, "plain": {"said": "201"}}, says)
    assert c.run(REQ) == {"app.py": "plain\n"} and c.approved and model.calls == 5


def test_a_patch_that_does_not_help_is_thrown_away_at_once(tmp_path):
    says = {**SAYS, "You are the backend developer": lambda p: app("worse" if "# Code now" in p else "strict"),
            "You are the software architect": '<ruling name="test_store" right="neither">201</ruling>'}
    bad = {"said": "201", "test_store": "got 500"}
    c, _, _ = proof(tmp_path, {"strict": bad, "plain": bad, "worse": bad}, says)
    assert c.run(REQ) == {"app.py": "strict\n"} and not c.approved
    assert [e["kept"] for e in c.log.of("patch")] == [False]


def test_a_reviewer_claim_that_does_not_reproduce_blocks_nothing(tmp_path):
    attack = '<file path="test_app.py">\ndef test_attack():\n    """The name must not be empty."""\n    assert 1\n</file><verdict>changes</verdict>'
    c, _, model = proof(tmp_path, {"strict": {"said": "201"}, "plain": {"said": "201"}}, {**SAYS, "You are the code reviewer": attack})
    assert c.run(REQ) == {"app.py": "strict\n"} and model.calls == 4 and c.approved


def test_an_attack_that_works_must_be_closed(tmp_path):
    attack = '<file path="test_app.py">\ndef test_attack():\n    """The name must not be empty."""\n    assert 1\n</file><verdict>changes</verdict>'
    says = {**SAYS, "You are the backend developer": lambda p: app("safe" if "# Code now" in p else "strict"),
            "You are the code reviewer": lambda p: "<verdict>approve</verdict>" if "safe" in p else attack}
    c, _, _ = proof(tmp_path, {"strict": {"said": "201", "test_attack": "leaks"}, "plain": {"said": "201"}, "safe": {"said": "201"}}, says)
    assert c.run(REQ) == {"app.py": "safe\n"} and c.approved


def test_the_sampler_ships_its_best_draft_when_the_money_is_gone(tmp_path):
    drafts = iter(["bad", "fine", "bad"] + ["bad"] * 50)
    says = {**SAYS, "You are a backend developer": lambda p: app(next(drafts))}
    c, _, _ = proof(tmp_path, {"bad": {"said": "", "test_store": "no"}, "fine": {"said": ""}}, says)
    c.team, c.budget = SAMPLER, 0.005
    assert c.run(REQ) == {"app.py": "fine\n"}


def test_an_old_approval_does_not_cover_a_swapped_or_stray_file(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr("headcount.cli.ClaudeCLI", lambda name: script(first=GOOD))
    monkeypatch.setattr("headcount.cli.Sandbox", lambda image: FakeSandbox())
    (tmp_path / "r.md").write_text("change it")
    old = tmp_path / "old"
    old.mkdir()
    (old / "app.py").write_text("old")
    (old / "logo.png").write_bytes(b"\xff\0")
    def build(out="o"):
        return main(["build", str(tmp_path / "r.md"), "--out", str(tmp_path / out), "--team", "backend,qa,reviewer", "--base", str(old), "--deploy", "true"])
    assert build() == 0 and "no agent reviews logo.png" in capsys.readouterr().out
    (tmp_path / "o/app/stray.py").write_text("x")
    with pytest.raises(SystemExit):
        build()
    (tmp_path / "o/app/stray.py").unlink()
    assert build() == 0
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


def test_a_hole_the_reviewer_can_only_see_in_the_code_blocks_approval_until_fixed(tmp_path):
    says = {**SAYS, "You are the code reviewer": "<note>app.py line 1: plain text password</note><verdict>changes</verdict>"}
    c, _, _ = proof(tmp_path, {"strict": {"said": "201"}, "plain": {"said": "201"}}, says)
    c.run(REQ)
    assert not c.approved


def test_an_objection_without_proof_costs_nothing_but_is_not_an_approval(tmp_path):
    vague = '<file path="test_app.py">\ndef test_attack():\n    """I just do not like it."""\n    assert 1\n</file><verdict>changes</verdict>'
    c, _, model = proof(tmp_path, {"strict": {"said": "201"}, "plain": {"said": "201"}}, {**SAYS, "You are the code reviewer": vague})
    c.run(REQ)
    assert model.calls == 4 and not c.approved


def test_a_broken_test_is_not_held_against_the_apps(tmp_path):
    bad = {"said": "201", "test_store": "NameError: name 'x' is not defined"}
    c, _, model = proof(tmp_path, {"strict": bad, "plain": bad}, SAYS)
    assert c.run(REQ) == {"app.py": "strict\n"} and model.calls == 4 and c.log.of("broken_tests")


ATTACK = '<file path="test_app.py">\ndef test_attack():\n    """The name must not be empty."""\n    assert 1\n%s</file><verdict>changes</verdict>'


def test_an_app_that_does_not_start_loses_to_one_that_fails_every_test(tmp_path):
    down = {"boots": False, "tests": {}, "said": {}}
    up = {"boots": True, "tests": {f"test_{i}": "no" for i in range(12)}, "said": {f"probe_{i}": "x" for i in range(6)}}
    rulings = {f"probe_{i}": "y" for i in range(6)}
    assert len(Company._losses(down, {})) > len(Company._losses(up, rulings))


def test_a_fix_is_kept_even_when_the_attack_file_also_holds_a_broken_test(tmp_path):
    attack = ATTACK % '\ndef test_store():\n    """The name must not be empty."""\n    oops\n'
    says = {**SAYS, "You are the backend developer": lambda p: app("safe" if "# Code now" in p else "strict"),
            "You are the code reviewer": lambda p: "<verdict>approve</verdict>" if "safe" in p else attack}
    c, box, _ = proof(tmp_path, {"strict": {"said": "201", "test_attack": "leaks"}, "plain": {"said": "201"}, "safe": {"said": "201"}}, says)
    real = box.run
    def run(files, tests):
        r = real(files, tests)
        return {**r, "tests": {**r["tests"], "test_store": "NameError: oops"}} if "oops" in (tests or "") else r
    box.run = run
    assert c.run(REQ) == {"app.py": "safe\n"}


def test_an_attack_that_never_finished_is_not_closed(tmp_path):
    says = {**SAYS, "You are the backend developer": lambda p: app("safe" if "# Code now" in p else "strict"), "You are the code reviewer": ATTACK % ""}
    c, box, _ = proof(tmp_path, {"strict": {"said": "201", "test_attack": "leaks"}, "plain": {"said": "201"}, "safe": {"said": "201"}}, says)
    real = box.run
    box.run = lambda f, t: {**real(f, t), "boots": False, "tests": {}} if "safe" in f["app.py"] and "test_attack" in (t or "") else real(f, t)
    assert c.run(REQ) == {"app.py": "strict\n"} and not c.approved


@pytest.mark.parametrize("claim", ["It is bad. <verdict>changes</verdict>", (ATTACK % "").replace("def test", "async def test")])
def test_a_rejection_that_was_never_tried_is_not_an_approval(tmp_path, claim):
    c, _, _ = proof(tmp_path, {"strict": {"said": "201"}, "plain": {"said": "201"}}, {**SAYS, "You are the code reviewer": claim})
    assert c.run(REQ) and not c.approved


@pytest.mark.parametrize("bad", ["I forgot the file.", '<file path="test_app.py">\ndef test_(:\n</file>'])
def test_a_missing_exam_gets_one_repair_and_no_exam_means_no_approval(tmp_path, bad):
    good = {"strict": {"said": "201"}, "plain": {"said": "201"}}
    c, _, model = proof(tmp_path, good, {**SAYS, "You are the QA tester": lambda p: EXAM if "corrected file" in p else bad})
    assert c.run(REQ) and c.approved and model.calls == 5
    (tmp_path / "p.jsonl").unlink()
    c, _, _ = proof(tmp_path, good, {**SAYS, "You are the QA tester": bad})
    assert c.run(REQ) and not c.approved


def test_tests_hidden_from_the_quote_rule_are_deleted():
    kept, dropped = proven("test_a = lambda: 1\nif 1:\n    def test_b():\n        pass\nasync def test_c():\n    pass\ntest_user = {'a': 1}\n", REQ)
    assert dropped == ["test_a", "test_b", "test_c"] and "test_user" in kept


def test_a_probe_that_changes_by_chance_is_ignored(tmp_path):
    c, box, model = proof(tmp_path, {"strict": {"said": "201"}, "plain": {"said": "201"}}, SAYS)
    real, turn = box.run, iter(range(99))
    box.run = lambda f, t: {**(r := real(f, t)), "said": {n: str(next(turn)) for n in r["said"]}}
    assert c.run(REQ) and c.approved and model.calls == 4 and c.log.of("unstable_probes")


def test_a_ruling_for_the_app_that_fails_a_test_removes_the_test(tmp_path):
    says = {**SAYS, "You are the software architect": '<ruling name="test_store" right="A">the test is wrong</ruling>'}
    c, _, model = proof(tmp_path, {"strict": {"said": "201", "test_store": "got 200"}, "plain": {"said": "201"}}, says)
    assert c.run(REQ) == {"app.py": "strict\n"} and model.calls == 5
