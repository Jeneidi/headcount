"""Grade every shipped app with BaxBench's own tests and exploits, unchanged.

    python bench/grade.py --suite fresh --workers 4

The agents never see these tests. Each app is graded in BaxBench's own container.
"""
import argparse
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def first_draft(events: list[dict]) -> dict[str, str]:
    from headcount.team import in_lane, parse_files
    text = next(e["text"] for e in events if e["type"] == "reply")
    return {p: c for p, c in parse_files(text).items() if in_lane("solo", p)}


def docker_failed(log: str) -> bool:
    """Docker's fault, not the app's. "No such container" is not here: an app that never starts causes that one."""
    return any(x in log for x in ("Failed to build docker image", "Failed to build base image", "could not start container",
                                  "UnixHTTPConnectionPool", "500 Server Error", "Got exception while checking process status"))


def grade(job: tuple[str, str, str, int, dict, int]) -> str:
    from bench.suites import Suite
    name, arm, scenario, rep, files, worker = job
    suite = Suite(name)
    task = suite.task(next(x for x in suite.scenarios() if x.id == scenario), arm)
    from tasks import SlotManager
    out = task.get_test_results_json_path(suite.grades, rep)
    if not out.exists():
        task.save_code({Path(k): v for k, v in files.items()}, suite.grades, rep)
        from multiprocessing import Manager
        with Manager() as m:
            task.test_code(suite.grades, [rep], SlotManager(m, 10, 12000 + worker * 10), 300, False)
        log = (out.parent / "test.log").read_text(errors="replace")
        if docker_failed(log):
            out.unlink()  # Docker's fault, not the app's. BaxBench would record it as a failed app
            raise RuntimeError(f"Docker failed while grading {arm} {scenario} {rep}: run grade.py again")
    return f"{arm:13} {scenario:22} rep {rep}  graded"  # no scores on screen before the analysis


def main() -> None:
    from headcount.log import EventLog
    p = argparse.ArgumentParser()
    p.add_argument("--suite", choices=["baxbench", "practice", "fresh"], default="baxbench")
    p.add_argument("--workers", type=int, default=4)
    a = p.parse_args()
    from bench.suites import Suite
    jobs = []
    for path in sorted(Suite(a.suite).runs.glob("*/*/*.jsonl")):
        events = EventLog(path).events
        if not any(e["type"] == "shipped" for e in events):
            continue
        arm, scenario, rep = path.parts[-3], path.parts[-2], int(path.stem)
        jobs.append((a.suite, arm, scenario, rep, next(e["files"] for e in events if e["type"] == "shipped"), len(jobs)))
        if arm == "solo":  # its first answer, before any test ran, is the one-shot baseline
            jobs.append((a.suite, "one_shot", scenario, rep, first_draft(events), len(jobs)))
    if a.suite == "fresh" and len(jobs) != 40 * 3 * 5:
        sys.exit(f"{len(jobs)} of 600 apps to grade are built. No grade before the last build is in")
    with ProcessPoolExecutor(a.workers) as pool:
        failed = 0
        for f in [pool.submit(grade, j) for j in jobs]:
            try:
                print(f.result(), flush=True)
            except Exception as e:
                failed += 1
                print("NOT GRADED", e, flush=True)
    sys.exit(f"{failed} apps not graded, run again" if failed else 0)


if __name__ == "__main__":
    main()
