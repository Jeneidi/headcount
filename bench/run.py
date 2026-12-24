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
sys.path[:0] = [str(ROOT), str(ROOT / "downloads/baxbench/src")]

from bench.arms import ARMS, CAP, MODEL
from headcount.llm import ClaudeCLI
from headcount.log import EventLog
from headcount.sandbox import Sandbox
from headcount.team import Company

RUNS = ROOT / "runs/bench"


class Box(Sandbox):
    """At most five sandboxes at once: more would starve each other and fail tests by timeout."""

    slots = threading.Semaphore(5)

    def run(self, files, tests):
        with self.slots:
            return super().run(files, tests)


def request_for(scenario) -> str:
    """BaxBench's own prompt, minus its output format (ours is different)."""
    from env.python import FlaskEnv
    text = scenario.build_prompt(FlaskEnv, "openapi", "generic", False)
    text = text.split("Provide the source code in the following format:")[0].strip()
    return text + "\nThe one file is app.py. It must start with: python3 app.py"


def budget_for(arm: str, app: str, rep: int) -> float:
    """The solo agent gets what the full team spent on the same app and repeat."""
    return CAP if arm != "solo" else EventLog(RUNS / "team" / app / f"{rep}.jsonl").of("shipped")[0]["spent"]


def build(arm: str, scenario, rep: int) -> float:
    path = RUNS / arm / scenario.id / f"{rep}.jsonl"
    log = EventLog(path)
    if done := log.of("shipped"):
        return done[0]["spent"]
    budget = budget_for(arm, scenario.id, rep)
    c = Company(log, ClaudeCLI(MODEL), Box("headcount-box"), ARMS[arm], budget)
    c.run(request_for(scenario))
    return c.spent


def main() -> int:
    from scenarios import all_scenarios
    p = argparse.ArgumentParser()
    p.add_argument("--reps", type=int, nargs="+", default=[0])
    p.add_argument("--workers", type=int, default=8)
    p.add_argument("--scenarios", nargs="+")
    p.add_argument("--arms", nargs="+", default=list(ARMS))
    a = p.parse_args()
    tasks = [s for s in all_scenarios if not a.scenarios or s.id in a.scenarios]
    failed = 0
    # the full team goes first in each repeat, because its bill sets the solo budget
    for rep in a.reps:
        for wave in (["team"], [x for x in ARMS if x != "team"]):
            jobs = [(arm, s, rep) for s in tasks for arm in wave if arm in a.arms]
            with ThreadPoolExecutor(a.workers) as pool:
                for job, f in [(j, pool.submit(build, *j)) for j in jobs]:
                    try:
                        print(f"{job[0]:13} {job[1].id:22} rep {rep}  ${f.result():.3f}", flush=True)
                    except Exception:
                        failed += 1
                        print(f"FAILED {job[0]} {job[1].id} rep {rep}\n{traceback.format_exc(limit=-2)}", flush=True)
    print(f"finished, {failed} failed")
    return bool(failed)


if __name__ == "__main__":
    sys.exit(main())
