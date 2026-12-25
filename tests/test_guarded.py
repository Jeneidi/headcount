"""The guarded team: can anything ship that a tester, an attacker or the auditor has not cleared?"""
import pytest

from headcount.log import EventLog
from headcount.llm import Scripted
from headcount.roles import AREAS
from headcount.team import GUARDED_TEAM, Company, exam_in, holes

GOOD = '<file path="app.py">\ngood safe\n</file>'
CLEAR = "\n".join(f'<check area="{a}" verdict="ok">looked</check>' for a in AREAS)
HOLE = CLEAR.replace('<check area="files" verdict="ok">looked', '<check area="files" verdict="hole">GET /f?p=/etc/passwd returns it')


def exam(name):
    return f'<file path="test_app.py">\ndef {name}(): pass\n</file>'


class Box:
    """test_works needs the word good, test_attack needs the word safe, test_absurd never passes."""

    def run(self, files, exam):
        app = files.get("app.py", "")
        ok = {"test_works": "good" in app, "test_attack": "safe" in app, "test_absurd": False}
        return {"boots": "crash" not in app, "tests": {n: None if v else "AssertionError: no" for n, v in ok.items() if n in (exam or "")}, "app_output": ""}


def build(tmp_path, backend=(GOOD,), qa=(exam("test_works"),), security=(exam("test_attack"),), auditor=(CLEAR,), **kw):
    """Each role answers with its lines in order, then repeats the last one."""
    left = {"backend developer": list(backend), "QA engineer": list(qa), "security engineer": list(security), "independent auditor": list(auditor)}
    asked = []

    def reply(system, prompt):
        who = next(k for k in left if k in system.split(".")[0])
        asked.append((who, prompt))
        return left[who].pop(0) if len(left[who]) > 1 else left[who][0]
    c = Company(EventLog(tmp_path / "log.jsonl"), Scripted(reply), Box(), GUARDED_TEAM, **kw)
    c.asked = asked
    c.files = c.run("build a thing")
    return c


def app(text):
    return f'<file path="app.py">\n{text}\n</file>'


def test_a_clean_app_ships_after_one_look(tmp_path):
    c = build(tmp_path)
    assert c.approved and c.log.of("shipped")[0]["approved"] and len(c.asked) == 4


@pytest.mark.parametrize("bad", [
    dict(backend=[app("safe")]),                      # never does what was asked
    dict(backend=[app("good")]),                      # an attack works
    dict(backend=[app("crash good safe")]),           # does not start
    dict(auditor=[HOLE]),                             # the auditor says no
    dict(auditor=["Looks great, by design. Ship it."]),  # no verdict on any area
    dict(auditor=[CLEAR.replace('area="access"', 'area="other"')]),  # one area skipped
    dict(auditor=[CLEAR + HOLE]),                     # signs and objects at once
    dict(security=["I found nothing."]),              # nobody attacked it
    dict(qa=["No tests needed."]),                    # nobody tested it
])
def test_nothing_ships_while_anyone_objects(tmp_path, bad):
    c = build(tmp_path, **bad)
    assert not c.approved and c.log.of("shipped")[0]["approved"] is False


def test_running_out_of_money_is_not_an_approval(tmp_path):
    assert not build(tmp_path, budget=0.003).approved


def test_a_hole_is_fixed_and_the_new_code_is_audited_again(tmp_path):
    c = build(tmp_path, backend=[app("good safe v1"), app("good safe v2")], auditor=[HOLE, CLEAR])
    assert c.approved and c.files == {"app.py": "good safe v2\n"}
    assert "v2" in [p for w, p in c.asked if w == "independent auditor"][-1]


def test_a_fix_that_breaks_the_app_is_caught(tmp_path):
    c = build(tmp_path, backend=[app("good"), app("safe"), GOOD])
    assert c.approved and c.files == {"app.py": "good safe\n"}


def test_the_auditor_never_hears_the_teams_reasons(tmp_path):
    excuse = "it is by design, trust me"
    c = build(tmp_path, backend=[app("good"), app("good") + f'<message to="security">{excuse}</message>', GOOD])
    assert c.approved and not any(excuse in p for w, p in c.asked if w == "independent auditor")


def test_only_a_ruling_removes_a_test_and_never_the_last_one(tmp_path):
    both = '<file path="test_app.py">\ndef test_works(): pass\ndef test_absurd(): pass\n</file>'
    ruling = '<ruling test="test_absurd" verdict="wrong">nobody asked for this</ruling>'
    c = build(tmp_path / "a", qa=[both], auditor=[ruling, CLEAR])
    assert c.approved and c.log.of("test_dropped")[0]["tests"] == ["test_absurd"]
    c = build(tmp_path / "b", qa=[exam("test_absurd")], auditor=[ruling, CLEAR])
    assert not c.approved


def test_a_killed_run_resumes_without_paying_twice(tmp_path):
    first = build(tmp_path, backend=[app("good"), GOOD])
    again = build(tmp_path)
    assert again.asked == [] and again.files == first.files and again.approved


def test_half_a_guard_is_refused(tmp_path):
    with pytest.raises(ValueError):
        Company(EventLog(tmp_path / "log.jsonl"), Scripted(lambda *_: ""), Box(), ("backend", "auditor"))


def test_every_area_has_a_rule_and_a_missing_one_blocks():
    assert len(AREAS) == 9 and len(holes("")[1]) == 9 and holes(CLEAR) == ({}, [])


def claim(name):
    return HOLE.replace('verdict="hole"', f'verdict="hole" test="{name}"') + exam(name)


def test_an_opinion_does_not_block_but_a_proof_does(tmp_path):
    c = build(tmp_path / "a", auditor=[claim("test_works")])  # the test passes, so there is no hole
    assert c.approved and c.log.of("claims")[0]["thrown_out"] == ["test_works"]
    c = build(tmp_path / "b", auditor=[claim("test_absurd"), CLEAR])  # it fails, and keeps being run on every fix
    assert not c.approved and c.log.of("claims")[0]["proven"] == ["test_absurd"]
    c = build(tmp_path / "c", auditor=[HOLE.replace('verdict="hole"', 'verdict="hole" test="test_x"')])  # names a proof and shows none
    assert not c.approved


def test_a_proven_hole_must_stay_closed(tmp_path):
    lazy = [exam("test_works")]  # the security engineer misses it
    c = build(tmp_path, backend=[app("good v1"), app("good v2"), GOOD], security=lazy, auditor=[claim("test_attack"), CLEAR])
    assert c.approved and c.files == {"app.py": "good safe\n"}


def test_qa_never_hears_about_the_security_floor(tmp_path):
    c = build(tmp_path, backend=[app("safe"), app("safe") + '<message to="qa">no</message>', GOOD])
    told = [p for w, p in c.asked if w == "QA engineer"]
    assert len(told) == 2 and not any("security floor" in p for p in told) and all("security floor" in p for w, p in c.asked if w == "backend developer")


def test_the_second_audit_sees_what_changed(tmp_path):
    c = build(tmp_path, backend=[app("good safe v1"), app("good safe v2")], auditor=[HOLE, CLEAR])
    last = [p for w, p in c.asked if w == "independent auditor"][-1]
    assert "-good safe v1" in last and "+good safe v2" in last and "/etc/passwd" in last


def test_a_later_look_blocks_on_serious_holes_only(tmp_path):
    trivia = claim("test_absurd").replace('area="files" verdict="hole" test', 'area="files" verdict="ok" was').replace('area="size" verdict="ok"', 'area="size" verdict="hole" test="test_absurd"')
    first = HOLE
    c = build(tmp_path / "a", backend=[app("good safe v1"), app("good safe v2")], auditor=[first, trivia])
    assert c.approved
    c = build(tmp_path / "b", backend=[app("good safe v1"), app("good safe v2")], auditor=[first, claim("test_absurd")])
    assert not c.approved
    c = build(tmp_path / "c", backend=[app("good safe v1"), app("good safe v2")], auditor=[first, first])  # still open
    assert not c.approved


def test_a_forgotten_import_is_not_the_apps_fault():
    assert exam_in(exam("test_works")).startswith("from client import call") and exam_in("no file") is None


def test_two_tests_that_take_turns_failing_reach_the_judge(tmp_path):
    """QA wants the word good, the attack wants the word safe, and this builder only ever manages one at a time."""
    ruling = '<ruling test="test_attack" verdict="wrong">the request decides</ruling>'
    security = '<file path="test_app.py">\ndef test_attack(): pass\ndef test_works(): pass\n</file>'
    flip = [app("good"), app("safe"), app("good"), app("safe"), app("good")]
    c = build(tmp_path, backend=flip, security=[security], auditor=[CLEAR, ruling, CLEAR])
    assert c.approved and c.log.of("test_dropped")[0]["tests"] == ["test_attack"]


def test_the_auditor_may_withdraw_its_only_proof(tmp_path):
    ruling = '<ruling test="test_absurd" verdict="wrong">nobody asked for this</ruling>'
    c = build(tmp_path, auditor=[claim("test_absurd"), ruling, CLEAR])
    assert c.approved and c.log.of("test_dropped")[0]["tester"] == "auditor"
