"""The company: a deterministic state machine that hires models to fill its roles.

Models propose, code decides. No agent can mark its own work as done: code merges
only after the sandbox has run the tests and the reviewer has signed off.
"""
from __future__ import annotations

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
from .roles import ROLES, TESTS
from .sandbox import Sandbox, safe

FULL_TEAM = ("pm", "architect", "backend", "qa", "reviewer")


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
            self._solo(request) if self.team == ("solo",) else self._company(request)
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
