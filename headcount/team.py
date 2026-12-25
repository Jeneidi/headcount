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


def without(tests: str, names: set[str]) -> str:
    return ast.unparse(ast.Module([n for n in ast.parse(tests).body if getattr(n, "name", "") not in names], []))


def bodies(tests: str, names: list[str]) -> str:
    return "\n\n".join(ast.unparse(n) for n in ast.parse(tests).body if getattr(n, "name", "") in names)


BROKEN = re.compile(r"NameError|ImportError|ModuleNotFoundError|TypeError: call\(\)")  # the test is at fault, not the app
SERIOUS = ("files", "queries", "pages", "access", "outside")  # someone gets at what is not theirs


def exam_in(text: str) -> str | None:
    """The test file in a tester's answer. A forgotten import would fail every test and say nothing about the app."""
    tests = parse_files(text).get("test_app.py")
    if tests and not re.search(r"^(from client import|import client)", tests, re.M):
        tests = "from client import call\n" + tests
    return tests


def holes(audit: str) -> tuple[dict[str, str], list[str]]:
    """What the auditor says is wrong: {test that proves it: finding}, and the findings that have no test.
    An area without a verdict is a finding too. Silence is not a signature."""
    claims, bare, seen = {}, [], set()
    for head, text in re.findall(r"<check ([^>]*)>(.*?)</check>", audit, re.S):
        tag = dict(re.findall(r'(\w+)="([^"]*)"', head))
        area, verdict = tag.get("area", ""), tag.get("verdict", "")
        if area in AREAS and verdict:
            seen.add(area)
            finding = f"{area}: {text.strip()}"
            if verdict in ("ok", "none"):
                continue
            if name := tag.get("test"):
                claims[name] = f"{claims[name]}\n{finding}" if name in claims else finding
            else:
                bare.append(finding)
    return claims, bare + [f"{a}: the auditor gave no verdict" for a in AREAS if a not in seen]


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
    rounds: int = 4  # fix rounds before the best version so far ships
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
        prove a hole with a test that fails. The app is approved when every test passes and every area is cleared."""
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
        exams: dict[str, str | None] = {"qa": exam_in(texts["qa"]), "security": None, "auditor": None}
        briefs = {"qa": plain, "security": brief, "auditor": brief}
        unproven: set[str] = set()  # areas with a finding but no test: they count at the first look, later only if still open
        still_open: set[str] = set()
        audited: tuple[dict[str, str], str] | None = None  # the code the auditor last saw, and what it found
        failures: Counter = Counter()  # (who, test): rounds it has failed in. Two sides that disagree take turns, so not only in a row

        rounds = self.rounds + 2  # three sides have to be satisfied here, not two
        for turn in range(rounds + 1):
            self.move("testing")
            self.best = (0, dict(files), None)  # a draft. Only an approval makes it a release
            trouble = {who: self._sit(who, exams, files, briefs[who]) for who in exams if who == "qa" or exams[who]}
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
                claims, bare = holes(said["auditor"])
                area = lambda finding: finding.partition(":")[0]
                if audited:  # QA's tests and the earlier proofs already guard the rest, so only a serious or a reopened hole counts now
                    claims = {n: f for n, f in claims.items() if area(f) in (*SERIOUS, *still_open)}
                    bare = [f for f in bare if area(f) in unproven or f.endswith("gave no verdict")]
                unproven = {area(f) for f in bare}
                proof = self._prove(claims, exam_in(said["auditor"]), files, exams)
                trouble["auditor"] = "\n\n".join(x for x in (proof, *bare) if x)
                still_open = unproven | {area(f) for n, f in claims.items() if f in proof}
                audited = dict(files), trouble["auditor"] or "Nothing."
                self.log.note("verdict", approved=not trouble["auditor"], text=said["auditor"])
            trouble = {who: text for who, text in trouble.items() if text}
            if not trouble:
                self.approved = True
                self.move("done")
                return
            if turn == rounds:
                break
            failing = {(who, n) for who in trouble if who in exams for n in re.findall(r"^(test\w+): ", trouble[who], re.M) if f"def {n}(" in (exams[who] or "")}
            failures.update(failing)
            if any(failures[x] > 1 for x in failing):  # two sides cannot agree, so someone who is on neither rules
                rivals = {(who, n) for who, n in failures if f"def {n}(" in (exams[who] or "")}
                if self._rule(rivals, exams, trouble, files, brief):
                    failures.clear()
                    continue
            self.move("fixing")
            findings = "\n\n".join(f"# From {who}\n{text}" + (f"\n\n# The tests from {who}\n{exams[who]}" if exams[who] else "") for who, text in trouble.items())
            for who, text in trouble.items():
                self.say(who, "builders", text)
            for role in self._builders():
                text = self.ask(role, f"{brief}\n\n# Code now\n{show(self._sees(role, files))}\n\n{findings}\n\nFix what is yours, and keep everything that works working. "
                                      "If nothing is yours, say so. To dispute a test, write <message to=\"qa\"> or <message to=\"security\">.")
                self._commit(role, text, files)
                for who in ("qa", "security"):  # nobody argues with the auditor
                    dispute = parse_messages(text, who)
                    if dispute and who in trouble:
                        self.say(role, who, dispute)
                        results = trouble[who].split("\nServer log:")[0]  # a traceback would show QA the code
                        answer = self.ask(who, f"{briefs[who]}\n\n# Your tests\n{exams[who]}\n\n# Results\n{results}\n\n# From {role}\n{dispute}")
                        self.say(who, role, parse_messages(answer, role))
                        exams[who] = exam_in(answer) or exams[who]
        self.log.note("out_of_rounds")

    def _prove(self, claims: dict[str, str], tests: str | None, files: dict[str, str], exams: dict) -> str:
        """Run the auditor's proofs. A test that fails stands, and stays for every later version. The rest is opinion."""
        if not claims:
            return ""
        report = self.check(files, tests) if tests else {"boots": True, "tests": {}}
        if not tests or report.get("test_file_error"):  # it claims a hole and shows nothing that runs: not a signature either
            return "\n\n".join(claims.values())
        stands = {n: f"{claims[n]}\n{n}: {err}" for n, err in report["tests"].items() if err and n in claims}
        self.log.note("claims", proven=sorted(stands), thrown_out=sorted(claims.keys() - stands.keys()))
        if stands:
            exams["auditor"] = (exams["auditor"] or "") + "\n" + without(tests, set(report["tests"]) - stands.keys()) + "\n"  # earlier proofs stay
        return "\n\n".join(stands.values())

    def _sit(self, who: str, exams: dict, files: dict[str, str], brief: str) -> str:
        """Run one tester's file. A file that tests nothing gets one repair, then blocks the release."""
        for chance in range(2):
            tests = exams[who]
            report = self.check(files, tests)
            wrong = problems(report)
            runs = tests and report["tests"] and not report.get("test_file_error")
            if not report["boots"] or (runs and (chance or not any(err and BROKEN.match(err) for err in report["tests"].values()))):
                return wrong
            wrong = wrong or "No tests ran: test_app.py is missing or has no test functions."
            if chance:
                return f"{who}'s tests do not run, so nothing is proven. {wrong}"
            self.say("sandbox", who, wrong)
            answer = self.ask(who, f"{brief}\n\n# Your tests\n{tests}\n\n# Result\n{wrong}\n\nWrite the corrected file.")
            exams[who] = exam_in(answer) or tests
        return ""

    def _rule(self, stuck: set[tuple[str, str]], exams: dict, trouble: dict, files: dict[str, str], brief: str) -> bool:
        """A test failed twice. The auditor sees it next to every other test that ever failed, because the two may
        contradict each other, and says who is wrong. A wrong test goes, but never the last one of QA or security."""
        result = lambda who, name: next((x for x in trouble.get(who, "").splitlines() if x.startswith(f"{name}: ")), "passes now, failed on an earlier version")
        points = "\n\n".join(f"## {name}, from {who}\n{bodies(exams[who], [name])}\nResult: {result(who, name)}" for who, name in sorted(stuck))
        text = self.ask("auditor", f"{brief}\n\n# Code\n{show(files)}\n\n# Tests to rule on\n{points}")
        self.say("auditor", "everyone", text)
        wrong = {n for n, v in re.findall(r'<ruling test="(\w+)" verdict="(\w+)">', text) if v == "wrong"}
        dropped = False
        for who in {w for w, _ in stuck}:
            names = {n for w, n in stuck if w == who} & wrong
            if names and (re.search(r"^def test", left := without(exams[who], names), re.M) or who == "auditor"):
                exams[who], dropped = left if "def test" in left else None, True  # the auditor may withdraw its only proof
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
