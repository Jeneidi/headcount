"""python hunt/report.py BASE [--draft]   every number of the contest. Without --draft it refuses to run on an unfinished one"""
import json, random, sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from hunt.score import at_planted, read, score

SIDES = {"crew": lambda n, r: n == f"crew-{r}", "plain, one run": lambda n, r: n == f"plain-{r}-1",
         "plain, same money": lambda n, r: n.startswith(f"plain-{r}-"), "briefed": lambda n, r: n == f"briefed-{r}"}


def interval(per_app: dict[str, float], draws: int = 10_000) -> tuple[float, float, float]:
    """The sum over kinds of app, and the middle 95% when whole kinds are drawn again."""
    rng, v = random.Random(0), list(per_app.values())
    sums = sorted(sum(rng.choices(v, k=len(v))) for _ in range(draws))
    return sum(v), sums[int(draws * .025)], sums[int(draws * .975) - 1]


def main() -> None:
    base, draft = Path(sys.argv[1]).resolve(), "--draft" in sys.argv
    key, points = json.loads((base / "key.json").read_text()), json.loads((base / "referee.json").read_text())
    runs = {d.name: {**json.loads((d / "run.json").read_text()), "findings": read(d / "pile/findings.json")} for d in sorted((base / "arms").iterdir())}
    reps = sorted({n.split("-")[1] for n in runs})
    code = {s: (base / "pile/services" / s / "app.py").read_text() for s in key}
    for p in points:
        p["by"] = {c["from"][0] for c in p["claims"]}
    judged = {tuple(c["from"]) for p in points for c in p["claims"]}
    due = {(n, i) for n, r in runs.items() for i, f in enumerate(r["findings"]) if not at_planted(key, code, f)}
    assert judged == due, f"claims and verdicts do not match: {sorted(judged ^ due)[:5]}"
    for r in reps:
        plain = [n for n in runs if n.startswith(f"plain-{r}-")]
        assert {f"crew-{r}", f"briefed-{r}", *(f"plain-{r}-{i + 1}" for i in range(len(plain)))} <= runs.keys() and plain, f"runs are missing in round {r}"
        assert sum(runs[n]["usd"] for n in plain) >= runs[f"crew-{r}"]["usd"], f"round {r}: one agent has not spent as much as the team"
    assert draft or reps == ["1", "2"], f"not finished: rounds {reps}"
    apps, out = {k["app"] for k in key.values()}, {"services": len(key), "kinds_of_app": len({k["app"] for k in key.values()}), "sides": {}, "crew_minus": {}}
    per = {what: {side: defaultdict(float) for side in SIDES} for what in ("ordinary", "all")}
    for side, mine in SIDES.items():
        rows = []
        for r in reps:
            names = [n for n in runs if mine(n, r)]
            real = [p for p in points if p["real"] is True and set(p["by"]) & set(names)]
            for p in real:
                for what in ("ordinary", "all") if p["ordinary"] else ("all",):
                    per[what][side][key[p["service"]]["app"]] += 1 / len(reps)
            s = score(key, [f for n in names for f in runs[n]["findings"]], code)
            rows.append({"runs": len(names), "ordinary": sum(p["ordinary"] for p in real), "real": len(real), "false": sum(p["real"] is False and bool(set(p["by"]) & set(names)) for p in points), "planted_found": s["found"], "planted": s["planted"],
                         "usd": round(sum(runs[n]["usd"] for n in names), 2), "minutes": round(sum(runs[n]["minutes"] for n in names), 1), "died": sum(not runs[n]["wrote"] or runs[n]["exit"] != 0 for n in names)})
        out["sides"][side] = rows
        print(f"{side:18}", *rows, sep="\n   ")
    for what in per:  # ordinary bugs against the same money is the primary comparison
        print(f"\n{what} real bugs nobody planted, crew minus the other, mean of the runs [95% interval over kinds of app]")
        out["crew_minus"][what] = {}
        for side in ("plain, same money", "plain, one run", "briefed"):
            d, lo, hi = out["crew_minus"][what][side] = interval({a: per[what]["crew"][a] - per[what][side][a] for a in apps})
            print(f"   {side:18} {d:+.1f} [{lo:+.1f}, {hi:+.1f}]")
    if not draft:
        (ROOT / "hunt/results.json").write_text(json.dumps(out, indent=1))


assert interval({"a": 1.0, "b": 1.0}) == (2.0, 2.0, 2.0) and interval({"a": 5.0, "b": -5.0})[1] < 0
if __name__ == "__main__":
    main()
