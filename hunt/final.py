"""python hunt/final.py PILE_DIR --reps 1 2   the whole contest on one pile: the team, one agent until it has spent as much, one agent with the team's checklist

PILE_DIR is what plant.py wrote (pile/ and key.json). Every run gets a clean copy and is kept. A finished run is never repeated.
"""
import argparse, json, re, shutil, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent


def bill(folder: Path) -> float:
    return json.loads((folder / "run.json").read_text())["usd"]


def once(base: Path, name: str, arm: str, task: Path | None = None) -> Path:
    """One run in a fresh copy. A run that breaks down by itself counts with whatever it has written. A usage limit or an
    outage is not its fault: everything stops, nothing is saved, and the run starts over next time."""
    d = base / "arms" / name
    if (d / "run.json").exists():
        return d
    shutil.rmtree(d, ignore_errors=True)
    shutil.copytree(base / "pile", d / "pile")
    p = subprocess.run([sys.executable, HERE / "run.py", arm, d / "pile", *([task] if task else [])], capture_output=True, text=True)
    said = json.loads(p.stdout.strip().splitlines()[-1])
    if said["usd"] is None or (said["exit"] and re.search(r"limit reached|usage limit|hit your|overloaded|API Error|network|ENOTFOUND", said["error"], re.I)):
        raise RuntimeError(f"{name} was cut off from outside: {said}")
    (d / "run.json").write_text(json.dumps(said))
    if not (d / "pile/findings.json").exists():
        (d / "pile/findings.json").write_text("[]")
    print(name, (d / "run.json").read_text(), flush=True)
    return d


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("base", type=Path)
    p.add_argument("--reps", type=int, nargs="+", default=[1, 2])
    a = p.parse_args()
    base = a.base.resolve()
    checklist = base / "briefed.md"  # the same task plus what the team's two reviewers look for, so the checklist is not mistaken for teamwork
    checklist.write_text((HERE / "TASK.md").read_text() + "\n" + (HERE / "CHECKLIST.md").read_text())
    for rep in a.reps:
        with ThreadPoolExecutor(3) as pool:
            team, first, _ = pool.submit(once, base, f"crew-{rep}", "crew"), pool.submit(once, base, f"plain-{rep}-1", "plain"), pool.submit(once, base, f"briefed-{rep}", "plain", checklist)
            team, spent, n = team.result(), bill(first.result()), 1
            while spent < bill(team):  # as many whole runs as it takes to spend at least what the team spent
                more = max(1, min(3, round((bill(team) - spent) / max(spent / n, 0.01))))
                spent += sum(bill(d) for d in pool.map(lambda i: once(base, f"plain-{rep}-{i}", "plain"), range(n + 1, n + more + 1)))
                n += more
        print(f"rep {rep}: team ${bill(team):.2f}, one agent ${spent:.2f} in {n} runs", flush=True)


if __name__ == "__main__":
    main()
