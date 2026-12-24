"""The company: a deterministic state machine that hires models to fill its roles.

Models propose, code decides. No agent can mark its own work as done: code merges
only after the sandbox has run the tests and the reviewer has signed off.
"""
from __future__ import annotations

import ast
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
from .roles import LITERAL, ROLES, TESTS
from .sandbox import Sandbox, safe

FULL_TEAM = ("pm", "architect", "backend", "qa", "reviewer")
PROOF_TEAM = ("backend", "rival", "prover", "referee", "attacker")  # see _proof_team
SAMPLER = ("prover", "rival")  # no teamwork: draft after draft until the money is gone, best one ships


BROKEN = re.compile(r"NameError|ImportError|ModuleNotFoundError|TypeError: call\(\)")  # the test is at fault, not the app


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


def proven(tests: str | None, request: str, kinds: tuple[str, ...] = ("test", "probe")) -> tuple[str, list[str]]:
    """Keep only the tests that quote a real line of the request. Returns the kept file and the dropped names."""
    def flat(s: str) -> str:
        return re.sub(r"\W+", " ", s).strip().lower()
    try:
        tree = ast.parse(tests or "")
    except (SyntaxError, ValueError):
        return "", ["the whole file: it is not valid Python"]
    source, kept, dropped = flat(request), [], []
    if not re.search(r"^(from client import|import client)", tests or "", re.M):
        kept.append(ast.parse("from client import call").body[0])
    for node in tree.body:
        name = getattr(node, "name", "")
        if isinstance(node, ast.FunctionDef) and name.startswith(("test", "probe")):
            quote = flat(ast.get_docstring(node) or "")
            quoted = len(quote) >= 10 and quote in source
            if not name.startswith(kinds) or (name.startswith("test") and not quoted):
                dropped.append(name)
                continue
        elif hidden := _hidden_tests(node):
            dropped += hidden
            continue
        kept.append(node)
    return ast.unparse(ast.Module(kept, [])), dropped


def _hidden_tests(node: ast.stmt) -> list[str]:
    """Tests written any other way than a plain function: async, lambda, or inside an if. They would dodge the quote rule."""
    names = [n.name for n in ast.walk(node) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
    if isinstance(node, ast.Assign) and isinstance(node.value, (ast.Lambda, ast.Name)):
        names += [t.id for t in node.targets if isinstance(t, ast.Name)]
    return [n for n in names if n.startswith(("test", "probe"))]


def without(tests: str, names: set[str]) -> str:
    return ast.unparse(ast.Module([n for n in ast.parse(tests).body if getattr(n, "name", "") not in names], []))


def bodies(tests: str, names: list[str]) -> str:
    return "\n\n".join(ast.unparse(n) for n in ast.parse(tests).body if getattr(n, "name", "") in names)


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
        if self.team != ("solo",) and ("solo" in self.team or not self._builders()):
            raise ValueError("a team needs a backend or frontend agent, and solo works alone")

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

    def check(self, files: dict[str, str], tests: str | None, again: bool = False) -> dict:
        """again really runs it a second time, to see which answers change by chance."""
        key = hashlib.sha256(json.dumps([files, tests, *(["again"] if again else [])], sort_keys=True).encode()).hexdigest()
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
            flow = {("solo",): self._solo, PROOF_TEAM: self._proof_team, SAMPLER: self._sampler}.get(self.team, self._company)
            flow(request)
        except OutOfBudget:
            self.log.note("out_of_budget")
        files = self.best[1]
        self.log.note("shipped", files=files, spent=round(self.spent, 6))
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
        brief = f"# Request\n{request}\n\n# House rules\n{LITERAL}"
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
                sender, review = "reviewer", self.ask("reviewer", f"{brief}\n\n# Code\n{show(files)}")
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

    # --- the second team ---

    @staticmethod
    def _losses(report: dict, expected: dict[str, str]) -> list[str]:
        """What this version still gets wrong: failed tests, and probes answered against a ruling."""
        if not report["boots"]:
            return ["the app does not start", *report["tests"], *expected] * 99  # worse than any app that runs
        return [n for n, err in report["tests"].items() if err] + [n for n, a in expected.items() if report["said"].get(n) != a]

    @staticmethod
    def _unusable(tests: str, dropped: list[str], reports) -> str:
        """Why the test file proves nothing, or "" if it is fine."""
        if error := next((r["test_file_error"] for r in reports if r.get("test_file_error")), ""):
            return error
        if not re.search(r"^def test", tests, re.M):
            return f"No test is left to run. Deleted because they do not quote the request word for word: {', '.join(dropped) or 'none, the file had no tests'}"
        return ""

    def _proof_team(self, request: str) -> None:
        """Two apps, built apart. Money goes only where they disagree or where someone proves a fault.

        A test needs a real quote from the request, a reviewer needs an attack that works, and a fix is kept
        only if it leaves fewer faults than before. So no agent's opinion alone can cost a round.
        """
        brief = f"# Request\n{request}"
        code = f"\n\n# The app as it is today\n{show(self.base)}" if self.base else ""
        self.move("building")
        makers = ("backend", "rival", "prover")
        with ThreadPoolExecutor(3) as pool:
            texts = dict(zip(makers, pool.map(lambda r: self.ask(r, f"{brief}{'' if r == 'prover' else code}\n\n{f'{LITERAL.splitlines()[1]} ' if r == 'backend' else ''}Do your part now."), makers)))
        apps: dict[str, dict[str, str]] = {}
        for side, role in (("A", "backend"), ("B", "rival")):
            apps[side] = dict(self.base)
            self._commit(role, texts[role], apps[side])
        self.best = (0, apps["A"], None)
        tests, dropped = proven(parse_files(texts["prover"]).get("test_app.py"), request)
        self.log.note("unproven", role="prover", tests=dropped)

        self.move("testing")
        reports = {side: self.check(files, tests) for side, files in apps.items()}
        if wrong := self._unusable(tests, dropped, reports.values()):  # one chance to repair the file, then go on without it
            again = self.ask("prover", f"{brief}\n\n# Your tests\n{tests}\n\n# Result\n{wrong}\n\nWrite the corrected file.")
            tests, dropped = proven(parse_files(again).get("test_app.py"), request)
            self.log.note("unproven", role="prover", tests=dropped)
            reports = {side: self.check(files, tests) for side, files in apps.items()}
        broken = {n for r in reports.values() for n, e in r["tests"].items() if e and BROKEN.match(e)}
        if broken:  # the test itself is wrong, which says nothing about the apps
            self.log.note("broken_tests", tests=sorted(broken))
            tests = without(tests, broken)
            reports = {side: {**r, "tests": {n: e for n, e in r["tests"].items() if n not in broken}} for side, r in reports.items()}
        if all(r["boots"] and r["said"] for r in reports.values()):
            shaky = {n for s, r in reports.items() for n, said in self.check(apps[s], tests, again=True)["said"].items() if said != r["said"].get(n)}
            if shaky:  # an answer that changes by itself cannot tell two apps apart
                self.log.note("unstable_probes", tests=sorted(shaky))
                tests = without(tests, shaky)
                reports = {s: {**r, "said": {n: v for n, v in r["said"].items() if n not in shaky}} for s, r in reports.items()}
        a, b = reports["A"], reports["B"]

        expected: dict[str, str] = {}
        rulings: dict[str, str] = {}
        if a["boots"] and b["boots"]:
            open_points = [n for n in a["tests"] if a["tests"][n] or b["tests"].get(n)] + [n for n in a["said"] if a["said"][n] != b["said"].get(n)]
            if open_points:
                self.move("ruling")
                def saw(r: dict, n: str) -> str:
                    return r["said"].get(n) or r["tests"].get(n) or "passes"
                points = "\n\n".join(f"## {n}\n{bodies(tests, [n])}\nA: {saw(a, n)}\nB: {saw(b, n)}" for n in open_points)
                text = self.ask("referee", f"{brief}\n\n# Points to rule on\n{points}")
                self.say("referee", "everyone", text)
                drop = set()
                for name, right, why in re.findall(r'<ruling name="(\w+)" right="(\w+)">(.*?)</ruling>', text, re.S):
                    if name not in open_points:
                        continue
                    wins = {"A": ["A"], "B": ["B"], "both": ["A", "B"]}.get(right, [])
                    if right == "drop" or any(reports[s]["tests"].get(name) for s in wins):  # the app that is right fails this test: the test is wrong
                        drop.add(name)
                        expected.pop(name, None)
                    elif name in a["said"] and right in ("A", "B"):
                        expected[name] = reports[right]["said"].get(name, "")
                    rulings[name] = why.strip()
                if drop:
                    tests = without(tests, drop)
                    reports = {side: {**r, "tests": {n: e for n, e in r["tests"].items() if n not in drop}} for side, r in reports.items()}
        side = min("AB", key=lambda s: len(self._losses(reports[s], expected)))  # a tie goes to A
        role, files = {"A": "backend", "B": "rival"}[side], apps[side]
        self.log.note("picked", app=side, losses={s: len(self._losses(r, expected)) for s, r in reports.items()})
        report = reports[side]

        def faults(r: dict) -> str:
            if not r["boots"]:
                return problems(r)
            lost = self._losses(r, expected)
            return "\n\n".join(f"## {n}\n{bodies(tests, [n])}\nYour app: {r['said'].get(n) or r['tests'].get(n)}\n{('Ruling: ' + rulings[n]) if n in rulings else ''}" for n in lost)

        def fix(why: str, rounds: int) -> None:
            """Patch, re-run, keep the patch only if it has fewer faults. Stop as soon as a patch does not help."""
            nonlocal files, report
            for _ in range(rounds):
                self.move("fixing")
                text = self.ask(role, f"{brief}\n\n# Code now\n{show(files)}\n\n# Proven faults\n{why}\n\nFix these and change nothing else.")
                new = dict(files)
                self._commit(role, text, new)
                self.move("testing")
                after = self.check(new, tests)
                better = len(self._losses(after, expected)) < len(self._losses(report, expected))
                self.log.note("patch", kept=better)
                if not better:
                    return
                files, report = new, after
                self.best = (0, files, tests)
                if not self._losses(report, expected):
                    return
                why = faults(report)

        self.best = (0, files, tests)
        if self._losses(report, expected):
            fix(faults(report), 2)

        for last in (False, True):
            self.move("review")
            text = self.ask("attacker", f"{brief}\n\n# Code\n{show(files)}")
            approves = text.rstrip().endswith("<verdict>approve</verdict>")
            self.log.note("verdict", approved=approves, text=text)
            hits, notes, refuted = {}, [], approves
            if not approves:
                attacks, dropped = proven(parse_files(text).get("test_app.py"), request, ("test",))
                self.log.note("unproven", role="attacker", tests=dropped)
                if attacks:
                    trial = self.check(files, attacks)
                    hits = {n: e for n, e in trial["tests"].items() if e and not BROKEN.match(e)}
                    dropped += [n for n, e in trial["tests"].items() if e and n not in hits]
                    refuted = trial["boots"] and bool(trial["tests"]) and not dropped  # every claim was really tried
                notes = re.findall(r"<note>(.*?)</note>", text, re.S)
                self.log.note("attacks", worked=sorted(hits), notes=len(notes))
            if not hits and not notes:  # nothing to fix. Shipping without a real yes still leaves it unapproved
                self.approved = refuted and bool(report["tests"]) and not self._losses(report, expected)
                self.move("done")
                return
            if last:
                return
            self.move("fixing")
            why = "\n\n".join([f"## {n}\n{bodies(attacks, [n])}\nYour app: {e}" for n, e in hits.items()] + [f"## Seen in the code\n{n.strip()}" for n in notes])
            answer = self.ask(role, f"{brief}\n\n# Code now\n{show(files)}\n\n# Proven faults\n{why}\n\nFix these and change nothing else. Valid requests must keep getting the same answers.")
            new = dict(files)
            self._commit(role, answer, new)
            self.move("testing")
            after = self.check(new, tests)
            closed = True
            if hits:  # only the attacks that worked count, and one that did not finish is not closed
                retry = self.check(new, attacks)
                closed = retry["boots"] and sum(1 for n in hits if retry["tests"].get(n, "not run")) < len(hits)
            kept = after["boots"] and closed and len(self._losses(after, expected)) <= len(self._losses(report, expected))
            self.log.note("patch", kept=kept)
            if not kept:
                return
            files, report = new, after
            self.best = (0, files, tests)

    def _sampler(self, request: str) -> None:
        """The baseline that research says is hardest to beat: many separate drafts, one exam, best score ships."""
        brief = f"# Request\n{request}\n\nDo your part now."
        with ThreadPoolExecutor(2) as pool:
            first, exam = pool.map(lambda r: self.ask(r, brief), ("rival", "prover"))
        tests, dropped = proven(parse_files(exam).get("test_app.py"), request, ("test",))
        repaired = False
        while True:
            files: dict[str, str] = {}
            self._commit("rival", first, files)
            report = self.check(files, tests)
            wrong = self._unusable(tests, dropped, [report])
            if wrong and not repaired:  # the same single chance the second team gets
                repaired = True
                again = self.ask("prover", f"{brief}\n\n# Your tests\n{tests}\n\n# Result\n{wrong}\n\nWrite the corrected file.")
                tests, dropped = proven(parse_files(again).get("test_app.py"), request, ("test",))
                report = self.check(files, tests)
            self._keep(files, tests, report)
            first = self.ask("rival", brief)

    def _builders(self) -> list[str]:
        return [r for r in self.team if r in ("backend", "frontend", "rival")]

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
