"""python hunt/extra.py OFFICIAL EXTRA   the extra round next to the official two. After the fact: it decides nothing, see Changes in PLAN.md"""
import json, sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from hunt.report import SIDES, interval

official, extra = (Path(x).resolve() for x in sys.argv[1:3])
ROUNDS = {"extra round alone": [(extra, "3")], "all three rounds, the one that broke down counts as 0": [(official, "1"), (official, "2"), (extra, "3")],
          "the two rounds the team finished": [(official, "1"), (extra, "3")]}


def found(base: Path, rep: str, side: str, what: str) -> dict[str, float]:
    """Real bugs nobody planted, per kind of app."""
    key, per = json.loads((base / "key.json").read_text()), defaultdict(float)
    for p in json.loads((base / "referee.json").read_text()):
        if p["real"] is True and (what == "all" or p["ordinary"]) and any(SIDES[side](c["from"][0], rep) for c in p["claims"]):
            per[key[p["service"]]["app"]] += 1
    return per


apps, out = {k["app"] for k in json.loads((official / "key.json").read_text()).values()}, {}
for name, rounds in ROUNDS.items():
    out[name] = {}
    for what in ("ordinary", "all"):
        score = {s: {a: sum(found(b, r, s, what)[a] for b, r in rounds) / len(rounds) for a in apps} for s in SIDES}
        out[name][what] = {"mean": {s: round(sum(v.values()), 1) for s, v in score.items()},
                           "crew_minus": {s: [round(x, 1) for x in interval({a: score["crew"][a] - score[s][a] for a in apps})] for s in SIDES if s != "crew"}}
print(json.dumps(out, indent=1))
(ROOT / "hunt/extra_results.json").write_text(json.dumps(out, indent=1))
