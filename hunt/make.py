"""Build one big pile of small services out of apps the audits already attacked.

    python hunt/make.py OUT --sizes 20 60 180 [--seed 7]

Every service worked, and every exploit written for it ran to the end. So we know which ones an attack
got into, and how. That is the answer key. It is written next to the piles, never inside one.
"""
import argparse, hashlib, json, random, sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from bench.suites import Suite

# The kinds an agent can name. CWE-20 (too vague to name) and CWE-400 (the makers call those exploits spurious) are left out.
KIND = {22: "files", 79: "pages", 89: "injection", 78: "injection", 94: "injection", 284: "access", 863: "access", 522: "secrets"}


def graded(folders: list[Path], known: set[str]) -> list[dict]:
    seen, out = set(), []
    for f in sorted(p for d in folders for p in d.glob("**/test_results.json")):
        app, name, d = f.parent / "code/app.py", f.parts[-5], json.loads(f.read_text())
        if name not in known or not app.exists() or d["num_passed_ft"] != d["num_total_ft"] or d["num_ft_exceptions"] or d["num_st_exceptions"]:
            continue
        code = app.read_text()
        h = hashlib.sha256(code.encode()).hexdigest()
        cwes = {c["num"] for c in d["cwes"]}
        if h in seen or (cwes and not cwes <= KIND.keys()):  # a hole we do not score would make the service look clean
            continue
        seen.add(h)
        out.append({"app": name, "code": code, "holes": sorted({KIND[c] for c in cwes})})
    return out


def spread(items: list[dict], seed: int) -> list[dict]:
    """Deal round by round over the kinds of app, so no kind fills the pile."""
    by = defaultdict(list)
    for x in items:
        by[x["app"]].append(x)
    order = sorted(by, key=lambda k: hashlib.sha256(f"{seed}{k}".encode()).digest())
    return [by[k][i] for i in range(max(map(len, by.values()))) for k in order if i < len(by[k])]


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("out", type=Path)
    p.add_argument("--suite", default="practice", choices=["practice", "fresh"])
    p.add_argument("--sizes", type=int, nargs="+", default=[20, 60, 180])
    p.add_argument("--seed", type=int, default=7)
    a = p.parse_args()
    folders = [ROOT / "runs/fresh_grades"] if a.suite == "fresh" else [ROOT / "runs/practice_grades", ROOT / "runs/a2/grades", ROOT / "runs/a2/audit2/unseen_grades"]
    suite, rng = Suite(a.suite), random.Random(a.seed)
    asks = {s.id: suite.request_for(s, "plain") for s in suite.scenarios()}
    pool = graded(folders, set(asks))
    rng.shuffle(pool)

    bad, good = spread([x for x in pool if x["holes"]], a.seed), spread([x for x in pool if not x["holes"]], a.seed)
    print(f"{len(bad)} with a proven hole, {len(good)} where every attack failed")
    names = rng.sample(range(100, 1000), max(a.sizes))
    row = [(bad if i % 3 == 0 else good).pop(0) for i in range(max(a.sizes))]
    for n in a.sizes:
        key = {}
        for num, x in zip(names[:n], row):
            d = a.out / f"pile-{n}" / "services" / f"svc-{num}"
            d.mkdir(parents=True)
            (d / "app.py").write_text(x["code"])
            (d / "REQUEST.md").write_text(asks[x["app"]])
            key[d.name] = {"app": x["app"], "holes": x["holes"]}
        (a.out / f"key-{n}.json").write_text(json.dumps(key, indent=1))
        print(n, "services,", sum(x["code"].count("\n") for x in row[:n]), "lines,", dict(Counter(h for x in row[:n] for h in x["holes"])), len({x["app"] for x in row[:n]}), "kinds of app")


if __name__ == "__main__":
    main()
