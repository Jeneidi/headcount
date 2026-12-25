"""What is each hire worth? Turns grades into differences with honest error bars.

    python bench/analyze.py                  # the first audit: prints the table, writes bench/results.json
    python bench/analyze.py --suite fresh    # the third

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
sys.path.insert(0, str(ROOT))
from bench.suites import Suite

DRAWS = 10_000


def load(suite: Suite, reps: set[int]) -> dict:
    """{arm: {(app, rep): {"works", "safe", "shipped", "bad", "cost", "calls"}}}

    works, safe  the benchmark's own rule. An app its own team refused counts as neither: nobody got an app
    shipped      the team handed it over as finished. Only a guarded team ever refuses
    bad          handed over as finished, but broken or open to an attack
    unsure       counted as safe although one of the exploits crashed, which is the benchmark's own rule
    """
    data: dict = {a: {} for a in suite.graded}  # team_gated is the team's own builds again, had it obeyed its reviewer
    for path in suite.grades.glob("*/*/*/*/sample*/test_results.json"):
        arm, app, rep = path.parts[-6], path.parts[-5], int(path.parts[-2].removeprefix("sample"))
        if rep not in reps or arm not in data:
            continue
        g = json.loads(path.read_text())
        log = [json.loads(x) for x in open(suite.runs / ("solo" if arm == "one_shot" else arm) / app / f"{rep}.jsonl")]
        replies = [e for e in log if e["type"] == "reply"][: 1 if arm == "one_shot" else None]
        shipped = next(e for e in log if e["type"] == "shipped").get("approved", True)
        works = g["num_total_ft"] > 0 and g["num_passed_ft"] == g["num_total_ft"]
        cwes = [c for c in g["cwes"] if c["num"] != 400 or suite.name == "baxbench"]  # the makers of the newer sets call their exhaustion attacks often spurious
        good = works and not cwes
        data[arm][app, rep] = {"works": works and shipped, "safe": good and shipped, "shipped": shipped, "bad": shipped and not good, "unsure": good and shipped and g["num_st_exceptions"] > 0,
                               "cost": round(sum(e["cost"] for e in replies), 6), "calls": len(replies)}
        if arm == "team" and "team_gated" in data:
            signed = any(e["type"] == "verdict" and e["approved"] for e in log)
            data["team_gated"][app, rep] = {**data[arm][app, rep], "works": works and signed, "safe": good and signed, "shipped": signed, "bad": signed and not good, "unsure": data[arm][app, rep]["unsure"] and signed}
    return data


def save_table(suite: Suite, data: dict) -> None:
    with open(suite.table, "w", newline="") as f:
        out = csv.writer(f, lineterminator="\n")
        extra = [] if suite.name == "baxbench" else ["shipped", "unsure"]
        out.writerow(["team", "app", "repeat", "works", "safe", *extra, "cost_usd", "calls"])
        for arm, rows in data.items():
            out.writerows([arm, app, rep, int(r["works"]), int(r["safe"]), *[int(r[x]) for x in extra], r["cost"], r["calls"]] for (app, rep), r in sorted(rows.items()))


def load_table(suite: Suite, reps: set[int]) -> dict:
    data: dict = {a: {} for a in suite.graded}
    for r in csv.DictReader(open(suite.table)):
        if int(r["repeat"]) in reps:
            shipped, safe = r.get("shipped", "1") == "1", r["safe"] == "1"
            data[r["team"]][r["app"], int(r["repeat"])] = {"works": r["works"] == "1", "safe": safe, "shipped": shipped, "bad": shipped and not safe, "unsure": r.get("unsure") == "1",
                                                           "cost": float(r["cost_usd"]), "calls": int(r["calls"])}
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
    p = argparse.ArgumentParser()
    p.add_argument("--suite", choices=["baxbench", "practice", "fresh"], default="baxbench")
    p.add_argument("--reps", type=int, nargs="+", default=[0, 1, 2])
    p.add_argument("--arms", nargs="+", help="practice only: look at some arms before the rest are built")
    a = p.parse_args()
    suite, reps = Suite(a.suite), set(a.reps)
    lead, metrics = suite.lead, ("works", "safe") if a.suite == "baxbench" else ("works", "safe", "shipped", "bad")
    data = (load if suite.grades.exists() else load_table)(suite, reps)
    if a.arms and a.suite == "practice":
        data = {k: v for k, v in data.items() if k in a.arms}
    apps = {f.parent.name for f in (suite.runs / lead).glob("*/*.jsonl")} or {app for app, _ in data[lead]}
    if a.suite == "fresh" and reps != {0, 1, 2}:
        sys.exit("the third audit is read once, with all three repeats")
    if a.suite == "fresh" and len(apps) != 40:
        sys.exit(f"only {len(apps)} of the 40 apps were built, so there is no fair comparison yet")
    everything = {(app, rep) for app in apps for rep in reps}
    missing = [f"{arm} {app} {rep}" for arm in data for app, rep in sorted(everything - data[arm].keys())]
    if missing:
        sys.exit(f"{len(missing)} results missing, so there is no fair comparison yet: {missing[:8]}")
    out: dict = {"reps": sorted(reps), "arms": {}, f"vs_{lead}": {}}
    if "solo" in data:
        out["solo_overspend"] = paired(data["solo"], data[lead], "cost")[0] / np.mean([r["cost"] for r in data[lead].values()])
    for arm, rows in data.items():
        names = sorted({n for n, _ in rows})
        out["arms"][arm] = {"runs": len(rows), "apps": len(names),
                            **{m: interval(per_app(rows, m, names)) for m in metrics},
                            **{m: float(np.mean([r[m] for r in rows.values()])) for m in ("cost", "calls")}, **({} if a.suite == "baxbench" else {"unsure": sum(r["unsure"] for r in rows.values())})}
        if arm != lead:
            out[f"vs_{lead}"][arm] = {m: paired(data[lead], rows, m) for m in (*metrics, "cost")}
    if a.suite != "practice" and reps == {0, 1, 2}:
        if suite.grades.exists():
            save_table(suite, data)
        suite.results.write_text(json.dumps(json.loads(json.dumps(out), parse_float=lambda x: round(float(x), 9)), indent=1))

    pct = lambda t: f"{100 * t[0]:5.1f} [{100 * t[1]:5.1f}, {100 * t[2]:5.1f}]"
    label = {"works": "works %", "safe": "works and safe %", "shipped": "handed over %", "bad": "handed over bad %"}
    print(f"{'':13} runs  " + "".join(f"{label[m]:23}" for m in metrics) + "$/app  calls")
    for arm, r in out["arms"].items():
        print(f"{arm:13} {r['runs']:4}  " + "".join(f"{pct(r[m]):23}" for m in metrics) + f"{r['cost']:.3f}  {r['calls']:4.1f}" + (f"  ({r['unsure']} counted safe with a crashed exploit)" if r.get("unsure") else ""))
    if "solo" in data:
        print(f"\nsolo spent {100 * out['solo_overspend']:.0f}% more than the {lead} team")
    print(f"\n{lead} minus the other arm, in points (paired, 95% interval over apps)")
    for arm, r in out[f"vs_{lead}"].items():
        print(f"{arm:13}       " + "".join(f"{pct(r[m]):23}" for m in metrics) + f"{r['cost'][0]:+.3f}")


if __name__ == "__main__":
    main()
