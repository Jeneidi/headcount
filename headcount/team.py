"""The company: a deterministic state machine that hires models to fill its roles.

Models propose, code decides. No agent can mark its own work as done: code merges
only after the sandbox has run the tests and the reviewer has signed off.
"""
from __future__ import annotations

import ast
import difflib
import hashlib
import json
import re
import threading
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import PurePosixPath

from .llm import Model
from .log import EventLog
from .roles import AREAS, HOUSE, PLAIN, ROLES, TESTS
from .sandbox import Sandbox, safe

FULL_TEAM = ("pm", "architect", "backend", "qa", "reviewer")
GUARDED_TEAM = ("backend", "qa", "security", "auditor")  # see _guarded


class OutOfBudget(Exception):
    pass


def parse_files(text: str) -> dict[str, str]:
    files = {}
    for path, body in re.findall(r'<file path="([^"\n]+)">\n?(.*?)\n?</file>', text, re.S):
        fenced = re.fullmatch(r"\s*```[\w+-]*\n(.*?)\n?```\s*", body, re.S)
        files[str(PurePosixPath(path))] = (fenced[1] if fenced else body) + "\n"
    return files


def parse_messages(text: str, to: str) -> str:
    return "\n".join(m.strip() for m in re.findall(rf'<message to="{to}">(.*?)</message>', text, re.S))


def in_lane(role: str, path: str) -> bool:
    try:
        safe(path)
    except ValueError:
        return False
    return path.lower().startswith("static/") == (role == "frontend") and path != "test_app.py"


def show(files: dict[str, str]) -> str:
    return "\n".join(f'<file path="{p}">\n{c}</file>' for p, c in sorted(files.items()))


def problems(report: dict) -> str:
    """What went wrong in the sandbox, or "" if everything passed."""
    if not report["boots"]:
        return f"The app does not start.\n{report['app_output']}"
    if report.get("test_file_error"):
        return f"test_app.py could not be loaded: {report['test_file_error']}"
    bad = [f"{name}: {err}" for name, err in report["tests"].items() if err]
    if not bad:
        return ""
    trace = report["app_output"] if "Traceback" in report["app_output"] else ""
    return f"{len(bad)} of {len(report['tests'])} tests fail.\n" + "\n".join(bad) + (f"\nServer log:\n{trace}" if trace else "")


def functions(tests: str | None) -> dict[str, str]:
    """{name: source} of the test functions in a file. Empty when the file is not valid Python."""
    try:
        return {n.name: ast.unparse(n) for n in ast.parse(tests or "").body if getattr(n, "name", "").startswith("test")}
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return {}


def without(tests: str, names: set[str]) -> str:
    return ast.unparse(ast.Module([n for n in ast.parse(tests).body if getattr(n, "name", "") not in names], []))


BROKEN = re.compile(r"NameError|ImportError|ModuleNotFoundError|TypeError: call\(\)")  # the test is at fault, not the app
SERIOUS = ("files", "queries", "pages", "access", "outside")  # someone gets at what is not theirs


def exam_in(text: str) -> str | None:
    """The test file in a tester's answer. A forgotten import would fail every test and say nothing about the app."""
    tests = parse_files(text).get("test_app.py")
    if tests and not re.search(r"^(from client import|import client)", tests, re.M):
        tests = "from client import call\n" + tests
    return tests


def holes(audit: str) -> list[tuple[str, str, list[str]]]:
    """What the auditor says is wrong: (area, finding, the tests that prove it).
    An area without a verdict is a finding too. Silence is not a signature."""
    found, seen = [], set()
    for head, text in re.findall(r"<check ([^>]*)>(.*?)</check>", audit, re.S):
        tag = dict(re.findall(r'(\w+)="([^"]*)"', head))
        area, verdict = tag.get("area", ""), tag.get("verdict", "")
        if area in AREAS and verdict:
            seen.add(area)
        if verdict not in ("ok", "none", ""):
            found.append((area, f"{area}: {text.strip()}", re.findall(r"test\w+", tag.get("test", "").replace("test_app.py", ""))))
    return found + [(a, f"{a}: the auditor gave no verdict", []) for a in AREAS if a not in seen]


def changes(old: dict[str, str], new: dict[str, str]) -> str:
    return "\n".join(line for p in sorted(old.keys() | new.keys())
                     for line in difflib.unified_diff(old.get(p, "").splitlines(), new.get(p, "").splitlines(), p, p, lineterm=""))


@dataclass
class Company:
    log: EventLog
    model: Model
    sandbox: Sandbox
    team: tuple[str, ...] = FULL_TEAM
    budget: float = 1.0  # US dollars. No call starts once this is spent
    rounds: int = 6  # fix rounds before the best version so far ships
    spent: float = 0.0
    approved: bool = False  # by the reviewer, in this run
    base: dict[str, str] = field(default_factory=dict)
    _turns: Counter = field(default_factory=Counter)
    _lock: threading.Lock = field(default_factory=threading.Lock)
    _running: int = 0  # calls in flight
    _dearest: float = 0.0  # the most any call has cost so far

    def __post_init__(self) -> None:
        if strangers := set(self.team) - set(ROLES):
            raise ValueError(f"no such role: {', '.join(sorted(strangers))}. Pick from {', '.join(ROLES)}")
        if len(self.team) != 1 or self.team[0] not in ("solo", "plain"):
            if {"solo", "plain"} & set(self.team) or not self._builders():
                raise ValueError("a team needs a backend or frontend agent, and solo works alone")
        if {"security", "auditor"} & set(self.team) and not {"qa", "security", "auditor"} <= set(self.team):
            raise ValueError("security, auditor and qa come together: one without the others signs off on what nobody checked")

    # --- the only two ways to touch the outside world ---

    def ask(self, role: str, prompt: str) -> str:
        self._turns[role] += 1
        system = ROLES[role]
        key = hashlib.sha256(json.dumps([self.model.name, role, self._turns[role], system, prompt]).encode()).hexdigest()
        event = self.log.done.get(key)
        if event is None:
            with self._lock:  # builders work at once: set aside the dearest call so far for each one still running
                if self.spent + self._running * self._dearest >= self.budget:
                    raise OutOfBudget
                self._running += 1
            cost = 0.0
            try:
                r = self.model(system, prompt)
                cost = r.cost
                event = self.log.append("reply", key=key, role=role, turn=self._turns[role], prompt=prompt, text=r.text,
                                        tokens_in=r.tokens_in, tokens_out=r.tokens_out, cost=r.cost, secs=round(r.secs, 1))
            except Exception as e:
                cost = getattr(e, "cost", 0.0)
                raise
            finally:
                self._pay(cost, running=-1)  # both at once, or another call could start in between
        else:
            self._pay(event["cost"])
        return event["text"]

    def _pay(self, cost: float, running: int = 0) -> None:
        with self._lock:
            self.spent += cost
            self._dearest = max(self._dearest, cost)
            self._running += running

    def check(self, files: dict[str, str], tests: str | None) -> dict:
        key = hashlib.sha256(json.dumps([files, tests], sort_keys=True).encode()).hexdigest()
        event = self.log.done.get(key)
        if event is None:
            event = self.log.append("check", key=key, report=self.sandbox.run(files, tests))
        return event["report"]

    def move(self, status: str) -> None:
        self.log.note("ticket_status", status=status, spent=round(self.spent, 6))

    def say(self, sender: str, to: str, text: str) -> None:
        if text:
            self.log.note("message", sender=sender, to=to, text=text)

    # --- how a request becomes an app ---

    def run(self, request: str, base: dict[str, str] | None = None, unseen: dict[str, bytes] | None = None) -> dict[str, str]:
        """base is an app that already exists, when the request is a change to it. unseen holds its fonts and
        images: no agent sees them, but swapping one makes this another build, so an old approval cannot cover it."""
        self.base, self.approved = base or {}, False
        prints = [[p, hashlib.sha256(c if isinstance(c, bytes) else c.encode()).hexdigest()] for p, c in sorted({**self.base, **(unseen or {})}.items())]
        start = {"base": hashlib.sha256(json.dumps(prints).encode()).hexdigest()} if prints else {}
        for old in self.log.of("start"):
            if (old["request"], old["team"], old["model"], old.get("base")) != (request, list(self.team), self.model.name, start.get("base")):
                raise ValueError(f"{self.log.path} belongs to another build. Use a new folder.")
        self.log.note("start", request=request, team=list(self.team), model=self.model.name, budget=self.budget, **start)
        self.best: tuple = (-2, {}, None)  # score, files, the tests that gave that score
        try:
            flow = self._guarded if "auditor" in self.team else {("solo",): self._solo, ("plain",): self._plain}.get(self.team, self._company)
            flow(request)
        except OutOfBudget:
            self.log.note("out_of_budget")
        files = self.best[1]
        self.log.note("shipped", files=files, spent=round(self.spent, 6), **({"approved": self.approved} if "auditor" in self.team else {}))
        return files

    @staticmethod
    def _score(report: dict) -> float:
        if not report["boots"]:
            return -1
        if report.get("test_file_error"):
            return 0  # nothing was tested, so this never beats a version whose tests ran
        return 1 / (1 + sum(1 for e in report["tests"].values() if e))

    def _keep(self, files: dict[str, str], tests: str | None, report: dict) -> None:
        """Remember the version with the fewest failures. Ties go to the newer one."""
        score, (best, old, old_tests) = self._score(report), self.best
        if old and score > 0 and tests != old_tests and files != old:
            best = self._score(self.check(old, tests))  # new tests: both versions sit the same exam
        if score >= best:
            self.best = (score, dict(files), tests)
        else:
            self.best = (best, old, tests if score > 0 else old_tests)

    def _company(self, request: str) -> None:
        brief = f"# Request\n{request}"
        code = {r: f"\n\n# The app as it is today\n{show(self._sees(r, self.base))}" if self.base else "" for r in self._builders()}
        if "pm" in self.team:
            text = self.ask("pm", f"{brief}\n\nBuilders on this team: {', '.join(self._builders())}")
            for owner, title, body in re.findall(r'<ticket owner="(\w+)" title="([^"]*)">(.*?)</ticket>', text, re.S):
                self.log.note("ticket", owner=owner, title=title, criteria=body.strip())
            brief += f"\n\n# Tickets from the product manager\n{text}"
        if "architect" in self.team:
            self.move("design")
            design = self.ask("architect", brief)
            self.say("architect", "everyone", design)
            brief += f"\n\n# Design from the architect\n{design}"

        self.move("building")
        makers = [*self._builders(), *(["qa"] if "qa" in self.team else [])]
        with ThreadPoolExecutor(len(makers)) as pool:  # nobody waits: the design is the contract
            texts = dict(zip(makers, pool.map(lambda role: self.ask(role, f"{brief}{code.get(role, '')}\n\nDo your part now."), makers)))
        files: dict[str, str] = dict(self.base)
        for role in self._builders():
            self._commit(role, texts[role], files)
        tests = parse_files(texts["qa"]).get("test_app.py") if "qa" in self.team else None

        for turn in range(self.rounds + 1):
            self.move("testing")
            report = self.check(files, tests)
            self._keep(files, tests, report)
            untested = "qa" in self.team and (not tests or (report["boots"] and not report["tests"]))
            if untested or report.get("test_file_error"):  # no tests ran because of QA's file: only QA can fix it
                if turn == self.rounds:
                    break
                wrong = problems(report) if report.get("test_file_error") else "No tests ran: test_app.py is missing or has no test functions."
                self.say("sandbox", "qa", wrong)
                answer = self.ask("qa", f"{brief}\n\n# Your tests\n{tests}\n\n# Result\n{wrong}\n\nWrite the corrected file.")
                tests = parse_files(answer).get("test_app.py", tests)
                continue
            sender, trouble = "qa" if tests else "sandbox", problems(report)
            if not trouble and "reviewer" in self.team:
                self.move("review")
                sender, review = "reviewer", self.ask("reviewer", f"{brief}\n\n# Code\n{show(files)}" + ("" if tests else "\n\n# Tests\nNone. Nobody has tested this app."))
                trouble = "" if review.rstrip().endswith("<verdict>approve</verdict>") else review  # the last word counts, not a quote
                self.log.note("verdict", approved=not trouble, text=review)
            if not trouble:
                self.approved = "reviewer" in self.team
                self.move("done")
                return
            if turn == self.rounds:
                break
            self.say(sender, "builders", trouble)
            self.move("fixing")
            for role in self._builders():
                text = self.ask(role, f"{brief}\n\n# Code now\n{show(self._sees(role, files))}\n\n# From {sender}\n{trouble}"
                                      + (f"\n\n# The tests\n{tests}" if sender == "qa" else "")
                                      + "\n\nFix what is yours. If nothing is yours, say so.")
                self._commit(role, text, files)
                dispute = parse_messages(text, "qa")
                if dispute and sender == "qa" and report["boots"]:  # other failures would show QA the code
                    self.say(role, "qa", dispute)
                    results = trouble.split("\nServer log:")[0]  # a traceback would show QA the code
                    answer = self.ask("qa", f"{brief}\n\n# Your tests\n{tests}\n\n# Results\n{results}\n\n# From {role}\n{dispute}")
                    self.say("qa", role, parse_messages(answer, role))
                    tests = parse_files(answer).get("test_app.py", tests)
        self.log.note("out_of_rounds")

    def _guarded(self, request: str) -> None:
        """Nobody here can wave a problem through, and nobody can block with an opinion. QA tests what was asked and
        never hears about the security floor, so it speaks for the ordinary user. The security engineer attacks the
        real code. The auditor sees only the request, the rules and the code, never the team's reasons, and has to
        prove a hole with a test that fails. The app is approved when every test passes and no objection of weight is left."""
        plain = f"# Request\n{request}\n\n# House rules\n{PLAIN}"
        brief = f"# Request\n{request}\n\n# House rules\n{HOUSE}"
        code = {r: f"\n\n# The app as it is today\n{show(self._sees(r, self.base))}" if self.base else "" for r in self._builders()}
        self.move("building")
        makers = [*self._builders(), "qa"]
        with ThreadPoolExecutor(len(makers)) as pool:
            texts = dict(zip(makers, pool.map(lambda r: self.ask(r, f"{plain if r == 'qa' else brief}{code.get(r, '')}\n\nDo your part now."), makers)))
        files = dict(self.base)
        for role in self._builders():
            self._commit(role, texts[role], files)
        exams: dict[str, str | None] = {"qa": exam_in(texts["qa"]), "security": None}  # and one more file for every hole the auditor proves
        briefs = {"qa": plain}
        still_open: set[str] = set()  # areas that blocked at the last look
        audited: tuple[dict[str, str], str] | None = None  # the code the auditor last saw, and what it found
        upheld: dict[tuple[str, str], dict[str, str]] = {}  # test: the code it was upheld against. Nobody asks again until the code changes
        failures: Counter = Counter()  # (who, test): rounds it has failed in. Two sides that disagree take turns, so not only in a row

        for turn in range(self.rounds + 1):
            self.move("testing")
            proof = None
            self.best = (0, dict(files), None)  # a draft. Only an approval makes it a release
            trouble = {who: self._sit(who, exams, files, briefs.get(who, brief)) for who in exams if who == "qa" or exams[who]}
            if not any(trouble.values()):
                self.move("audit")
                look = "Audit it."
                if audited:  # a second look checks the fixes. Without this, every round finds a smaller complaint
                    look = (f"You have audited this app before and found this:\n{audited[1]}\n\n# What changed since\n{changes(audited[0], files)}\n\n"
                            "Is each of those closed, and did the change open anything new? Every area still needs its block. "
                            "Code that did not change was cleared last time: object to it only if an attacker gets at something that is not theirs.")
                ask = {"auditor": f"{brief}\n\n# Code\n{show(files)}\n\n{look}"}
                if not exams["security"]:
                    ask["security"] = f"{brief}\n\n# Code\n{show(files)}\n\nWrite your attacks."
                with ThreadPoolExecutor(2) as pool:
                    said = dict(zip(ask, pool.map(lambda r: self.ask(r, ask[r]), ask)))
                if "security" in said:
                    exams["security"] = exam_in(said["security"])
                    trouble["security"] = self._sit("security", exams, files, brief)
                found = holes(said["auditor"])
                if audited:  # QA's tests and the earlier proofs already guard the rest, so only a serious or a reopened hole counts now
                    counts = lambda f: f[0] in (*SERIOUS, *still_open) or f[0] not in AREAS or f[1].endswith("gave no verdict")
                    if small := [f[1] for f in found if not counts(f)]:
                        self.log.note("waived", findings=small)
                    found = [f for f in found if counts(f)]
                files_before = len(exams)
                stands = self._prove(found, exam_in(said["auditor"]), files, exams)
                trouble["auditor"] = "\n\n".join(text for _, text in stands)
                still_open = {area for area, _ in stands}
                proof = [*exams.values()][-1] if len(exams) > files_before else None  # the builder has to see what it must pass
                audited = dict(files), trouble["auditor"] or "Nothing."
                self.log.note("verdict", approved=not trouble["auditor"], text=said["auditor"])
            trouble = {who: text for who, text in trouble.items() if text}
            if not trouble:
                self.approved = True
                self.move("done")
                return
            if turn == self.rounds:
                break
            failing = {(who, n) for who in trouble for n in re.findall(r"^(test\w+): ", trouble[who], re.M) if n in functions(exams.get(who))}
            failures.update(failing)
            if any(failures[x] > 1 and upheld.get(x) != files for x in failing):  # two sides cannot agree, so someone who is on neither rules
                rivals = {(who, n) for who, n in failures if n in functions(exams.get(who))}
                if self._rule(rivals, exams, trouble, files, brief, upheld):
                    failures.clear()
                    continue
            self.move("fixing")
            findings = "\n\n".join(f"# From {who}\n{text}" + (f"\n\n# The tests from {who}\n{tests}" if (tests := exams.get(who) or (proof if who == "auditor" else None)) else "") for who, text in trouble.items())
            for who, text in trouble.items():
                self.say(who, "builders", text)
            for role in self._builders():
                text = self.ask(role, f"{brief}\n\n# Code now\n{show(self._sees(role, files))}\n\n{findings}\n\nFix what is yours, and keep everything that works working. "
                                      "If nothing is yours, say so. If you are sure a test is wrong, leave it failing: the auditor rules on it, not you and not its author.")
                self._commit(role, text, files)
        self.log.note("out_of_rounds")

    def _prove(self, found: list, tests: str | None, files: dict[str, str], exams: dict) -> list[tuple[str, str]]:
        """Run the auditor's proofs and return the findings that stand. A claim is thrown out only when every test it
        names has run and passed. A proof that worked is kept as a file of its own and run on every later version."""
        claimed = {n for _, _, names in found for n in names}
        if not claimed:
            return [(area, text) for area, text, _ in found]
        report = self.check(files, tests) if tests else {"boots": False, "tests": {}}
        ran = {} if not report["boots"] or report.get("test_file_error") else report["tests"]
        failed = {n for n in claimed if ran.get(n)}
        stands = [(area, "\n".join([text, *(f"{n}: {ran[n]}" if n in failed else f"{n} did not run" for n in names if n in failed or n not in ran)]))
                  for area, text, names in found if not names or any(n in failed or n not in ran for n in names)]
        self.log.note("claims", proven=sorted(failed), not_run=sorted(claimed - ran.keys()), thrown_out=sorted(n for n in claimed & ran.keys() if not ran[n]))
        if failed:
            exams[f"auditor{len([w for w in exams if w.startswith('auditor')]) + 1}"] = without(tests, functions(tests).keys() - failed)
        return stands

    def _sit(self, who: str, exams: dict, files: dict[str, str], brief: str) -> str:
        """Run one tester's file. A file that tests nothing gets one repair, then blocks the release."""
        for chance in range(2):
            tests = exams[who]
            report = self.check(files, tests)
            wrong = problems(report)
            runs = tests and report["tests"] and not report.get("test_file_error")
            broken = {n for n, err in report["tests"].items() if err and BROKEN.match(err)}
            if not report["boots"] or (runs and (chance or not broken)):
                return wrong
            wrong = wrong or "No tests ran: test_app.py is missing or has no test functions."
            if chance:
                return f"{who}'s tests do not run, so nothing is proven. {wrong}"
            self.say("sandbox", who, wrong)
            answer = exam_in(self.ask(who.rstrip("0123456789"), f"{brief}\n\n# Your tests\n{tests}\n\n# Result\n{wrong}\n\nWrite the corrected file. Repair what is broken, remove no test, and keep every other test exactly as it is."))
            old, new = functions(tests), functions(answer)
            broken = broken or old.keys()  # nothing ran, so all of it may be at fault
            if answer and all(n in new and (n in broken or new[n] == old[n]) for n in old):  # a repair is no way to lose a test
                exams[who] = answer
        return ""

    def _rule(self, stuck: set[tuple[str, str]], exams: dict, trouble: dict, files: dict[str, str], brief: str, upheld: dict) -> bool:
        """A test failed twice. The auditor sees it next to every other test that ever failed, because the two may
        contradict each other, and says who is wrong. This is the only way a test ever goes, and QA and security keep one."""
        result = lambda who, name: next((x for x in trouble.get(who, "").splitlines() if x.startswith(f"{name}: ")), "passes now, failed on an earlier version")
        points = "\n\n".join(f"## {name}, from {who}\n{functions(exams[who])[name]}\nResult: {result(who, name)}" for who, name in sorted(stuck))
        text = self.ask("auditor", f"{brief}\n\n# Code\n{show(files)}\n\n# Tests to rule on\n{points}")
        self.say("auditor", "everyone", text)
        said: dict[tuple[str, str], set[str]] = {}
        for head in re.findall(r"<ruling ([^>]*)>", text):
            tag = dict(re.findall(r'(\w+)="([^"]*)"', head))
            whose = tag.get("from", "").lower()
            meant = [x for x in stuck if x[1] == tag.get("test") and whose in ("", x[0], x[0].rstrip("0123456789"))]
            if len(meant) == 1:  # a name that two testers use, without saying whose, settles nothing
                said.setdefault(meant[0], set()).add(tag.get("verdict", ""))
        wrong = {x for x, verdicts in said.items() if verdicts == {"wrong"} and upheld.get(x) != files}
        upheld.update({x: dict(files) for x in said.keys() - wrong})
        dropped = False
        for who in {w for w, _ in stuck}:
            names = {n for w, n in wrong if w == who}
            left = without(exams[who], names)
            if names and (functions(left) or who.startswith("auditor")):
                exams[who], dropped = left if functions(left) else None, True
                self.log.note("test_dropped", tester=who, tests=sorted(names))
        return dropped

    def _builders(self) -> list[str]:
        return [r for r in self.team if r in ("backend", "frontend")]

    @staticmethod
    def _sees(role: str, files: dict[str, str]) -> dict[str, str]:
        """Server code can hold secrets, and whatever the frontend agent sees can end up in the browser."""
        return {p: c for p, c in files.items() if role != "frontend" or p.startswith("static/")}

    def _commit(self, role: str, text: str, files: dict[str, str]) -> None:
        """Each builder may only write in their own lane, whatever they output."""
        for path, body in parse_files(text).items():
            if in_lane(role, path):
                files[path] = body
                self.log.note("commit", role=role, path=path, lines=body.count("\n"))
            else:
                self.log.note("blocked_write", role=role, path=path)

    def _plain(self, request: str) -> None:
        """One prompt, one answer, no advice, no tests: the way most people use a chatbot."""
        files = {p: c for p, c in parse_files(self.ask("plain", request)).items() if in_lane("solo", p)}
        self.best = (0, files, None)

    def _solo(self, request: str) -> None:
        """One agent, same model, same sandbox, spending until the budget is gone."""
        brief = f"# Request\n{request}\n\n# How to write tests\n{TESTS}"
        text = self.ask("solo", f"{brief}\n\nWrite the app and test_app.py.")
        files, tests = {}, None
        while True:
            new = parse_files(text)
            tests = new.pop("test_app.py", tests)
            files.update({p: c for p, c in new.items() if in_lane("solo", p)})
            report = self.check(files, tests)
            self._keep(files, tests, report)
            trouble = problems(report) or ("All your tests pass. Re-read the request line by line and look for a missed requirement, "
                                           "a security hole or a crash on odd input. Add tests for it and fix it. If you find nothing wrong, say so and write no files.")
            text = self.ask("solo", f"{brief}\n\n# Your code now\n{show(files)}\n\n# Your tests\n{tests}\n\n# Result\n{trouble}")
