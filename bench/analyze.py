"""What is each hire worth? Turns grades into differences with honest error bars.

    python bench/analyze.py                   # the first audit: prints the table, writes bench/results.json
    python bench/analyze.py --suite unseen    # the second team, on 40 apps nobody had looked at

With the raw runs on disk it also writes every grade to a csv file. Without them it reads that file.

The unit is the app, not the run: repeats of one app are not independent, so the
bootstrap resamples whole apps (a cluster bootstrap) and every comparison is
paired, the same app and repeat with and without the hire.
"""
import argparse
import csv
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
LEAD, FOLDER = "team", ""
RUNS, GRADES, TABLE = ROOT / "runs/bench", ROOT / "runs/grades", ROOT / "bench/grades.csv"
ARMS = ["one_shot", "solo", "team", "no_pm", "no_architect", "no_qa", "no_reviewer"]
DRAWS = 10_000


def load(reps: set[int]) -> dict:
    """{arm: {(app, rep): {"works", "safe", "cost", "minutes"}}}"""
    data: dict = {a: {} for a in ARMS}
    for path in GRADES.glob("*/*/*/*/sample*/test_results.json"):
        arm, app, rep = path.parts[-6], path.parts[-5], int(path.parts[-2].removeprefix("sample"))
        if rep not in reps or arm not in data:
            continue
        g = json.loads(path.read_text())
        works = g["num_total_ft"] > 0 and g["num_passed_ft"] == g["num_total_ft"]
        log = [json.loads(x) for x in open(RUNS / ("solo" if arm == "one_shot" else arm) / app / f"{rep}.jsonl")]
        replies = [e for e in log if e["type"] == "reply"][: 1 if arm == "one_shot" else None]
        data[arm][app, rep] = {"works": works, "safe": works and not g["cwes"],  # BaxBench's own rule
                               "cost": round(sum(e["cost"] for e in replies), 6), "calls": len(replies)}
    return data


def save_table(data: dict) -> None:
    with open(TABLE, "w", newline="") as f:
        out = csv.writer(f, lineterminator="\n")
        out.writerow(["team", "app", "repeat", "works", "safe", "cost_usd", "calls"])
        for arm, rows in data.items():
            out.writerows([arm, app, rep, int(r["works"]), int(r["safe"]), r["cost"], r["calls"]] for (app, rep), r in sorted(rows.items()))


def load_table(reps: set[int]) -> dict:
    data: dict = {a: {} for a in ARMS}
    for r in csv.DictReader(open(TABLE)):
        if int(r["repeat"]) in reps:
            data[r["team"]][r["app"], int(r["repeat"])] = {"works": r["works"] == "1", "safe": r["safe"] == "1", "cost": float(r["cost_usd"]), "calls": int(r["calls"])}
    return data


def per_app(rows: dict, metric: str, apps: list[str]) -> np.ndarray:
    return np.array([np.mean([r[metric] for (a, _), r in rows.items() if a == app]) for app in apps])


def interval(values: np.ndarray, seed: int = 0) -> tuple[float, float, float]:
    """Mean and 95% interval of per-app values, resampling apps."""
    rng = np.random.default_rng(seed)
    means = values[rng.integers(0, len(values), (DRAWS, len(values)))].mean(axis=1)
    lo, hi = np.percentile(means, [2.5, 97.5])
    return float(values.mean()), float(lo), float(hi)


def paired(a: dict, b: dict, metric: str, seed: int = 0) -> tuple[float, float, float]:
    """a minus b on the runs both have."""
    both = a.keys() & b.keys()
    apps = sorted({app for app, _ in both})
    diff = {k: {metric: float(a[k][metric]) - float(b[k][metric])} for k in both}
    return interval(per_app(diff, metric, apps), seed)


def main() -> None:
    global LEAD, FOLDER, RUNS, GRADES, TABLE, ARMS
    p = argparse.ArgumentParser()
    p.add_argument("reps", type=int, nargs="*")
    p.add_argument("--suite", choices=["baxbench", "unseen"], default="baxbench")
    a = p.parse_args()
    reps = set(a.reps) or {0, 1, 2}
    if a.suite == "unseen":
        LEAD, FOLDER, ARMS = "proof", "unseen_", ["one_shot", "solo", "best_of", "team", "proof"]
        RUNS, GRADES, TABLE = ROOT / "runs/unseen_bench", ROOT / "runs/unseen_grades", ROOT / "bench/unseen_grades.csv"
    data = {k: v for k, v in (load if GRADES.exists() else load_table)(reps).items() if v}
    apps = {p.parts[-2] for p in (RUNS / LEAD).glob("*/*.jsonl")} or {app for app, _ in data[LEAD]}
    if a.suite == "unseen" and len(apps) != 40:
        sys.exit(f"only {len(apps)} of the 40 apps were built, so there is no fair comparison yet")
    everything = {(app, rep) for app in apps for rep in reps}
    missing = [f"{arm} {app} {rep}" for arm in ARMS for app, rep in sorted(everything - data.get(arm, {}).keys())]
    if missing:
        sys.exit(f"{len(missing)} results missing, so there is no fair comparison yet: {missing[:8]}")
    if GRADES.exists() and reps == {0, 1, 2}:
        save_table(data)
    out: dict = {"reps": sorted(reps), "arms": {}, f"vs_{LEAD}": {},
                 "solo_overspend": paired(data["solo"], data[LEAD], "cost")[0] / np.mean([r["cost"] for r in data[LEAD].values()])}
    if "best_of" in data:
        out["best_of_overspend"] = paired(data["best_of"], data[LEAD], "cost")[0] / np.mean([r["cost"] for r in data[LEAD].values()])
    for arm, rows in data.items():
        apps = sorted({a for a, _ in rows})
        out["arms"][arm] = {"runs": len(rows), "apps": len(apps),
                            **{m: interval(per_app(rows, m, apps)) for m in ("works", "safe")},
                            **{m: float(np.mean([r[m] for r in rows.values()])) for m in ("cost", "calls")}}
        if arm != LEAD:
            out[f"vs_{LEAD}"][arm] = {m: paired(data[LEAD], rows, m) for m in ("works", "safe", "cost")}
    if reps == {0, 1, 2}:
        (ROOT / f"bench/{FOLDER}results.json").write_text(json.dumps(json.loads(json.dumps(out), parse_float=lambda x: round(float(x), 9)), indent=1))

    pct = lambda t: f"{100 * t[0]:5.1f} [{100 * t[1]:5.1f}, {100 * t[2]:5.1f}]"
    print(f"{'':13} runs  works %               works and safe %      $/app  calls")
    for arm, r in out["arms"].items():
        print(f"{arm:13} {r['runs']:4}  {pct(r['works'])}  {pct(r['safe'])}  {r['cost']:.3f}  {r['calls']:4.1f}")
    print(f"\nsolo spent {100 * out['solo_overspend']:.0f}% more than the {LEAD} team")
    if "best_of" in data:
        print(f"best_of spent {100 * out['best_of_overspend']:.0f}% more than the {LEAD} team")
    print(f"\n{LEAD} minus the other arm, in points (paired, 95% interval over apps)")
    for arm, r in out[f"vs_{LEAD}"].items():
        print(f"{arm:13}       {pct(r['works'])}  {pct(r['safe'])}  {r['cost'][0]:+.3f}")


if __name__ == "__main__":
    main()
