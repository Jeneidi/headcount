"""Build every benchmark app with every team shape. Resumable: run it again after a crash.

    python bench/run.py --reps 0 1 2 --workers 8 [--scenarios Forum Login]
"""
import argparse
import sys
import threading
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from bench.arms import CAP, MODEL
from bench.suites import Suite
from headcount.llm import ClaudeCLI
from headcount.log import EventLog
from headcount.sandbox import Sandbox
from headcount.team import Company


class Box(Sandbox):
    """At most five sandboxes at once: more would starve each other and fail tests by timeout."""

    slots = threading.Semaphore(5)

    def run(self, files, tests):
        with self.slots:
            return super().run(files, tests)


def build(suite: Suite, arm: str, scenario, rep: int) -> float:
    path = suite.runs / arm / scenario.id / f"{rep}.jsonl"
    log = EventLog(path)
    if done := log.of("shipped"):
        return done[0]["spent"]
    budget = CAP if arm not in suite.matched else EventLog(suite.runs / suite.lead / scenario.id / f"{rep}.jsonl").of("shipped")[0]["spent"]
    c = Company(log, ClaudeCLI(MODEL), Box("headcount-box"), suite.arms[arm], budget)
    c.run(suite.request_for(scenario))
    return c.spent


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--reps", type=int, nargs="+", default=[0])
    p.add_argument("--workers", type=int, default=8)
    p.add_argument("--scenarios", nargs="+")
    p.add_argument("--arms", nargs="+")
    p.add_argument("--suite", default="baxbench")
    a = p.parse_args()
    suite = Suite(a.suite)
    tasks = [s for s in suite.scenarios() if not a.scenarios or s.id in a.scenarios]
    failed = 0
    # the lead team goes first in each repeat, because its bill is the budget of the arms matched to it
    for rep in a.reps:
        for wave in ([suite.lead], [x for x in suite.arms if x != suite.lead]):
            jobs = [(arm, s, rep) for s in tasks for arm in wave if arm in (a.arms or suite.arms)]
            with ThreadPoolExecutor(a.workers) as pool:
                for job, f in [(j, pool.submit(build, suite, *j)) for j in jobs]:
                    try:
                        print(f"{job[0]:13} {job[1].id:22} rep {rep}  ${f.result():.3f}", flush=True)
                    except Exception:
                        failed += 1
                        print(f"FAILED {job[0]} {job[1].id} rep {rep}\n{traceback.format_exc(limit=-2)}", flush=True)
    print(f"finished, {failed} failed")
    return bool(failed)


if __name__ == "__main__":
    sys.exit(main())
