"""Plant known bugs in working apps and keep only the ones a test proves.

    python hunt/plant.py OUT --suite practice --count 60 --bad 20 [--seed 7] [--workers 6]

Ordinary bugs, not security holes: the app stops doing what the customer asked for. A bug counts when the same
tests, run in the sandbox, show three things: normal use works before and after, the request's promise holds
on the app as it was, and it is broken on the changed one. Nobody's opinion is asked.
"""
import argparse, difflib, json, random, re, sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from bench.suites import Suite
from headcount.llm import ClaudeCLI, ModelError
from headcount.roles import TESTS
from headcount.sandbox import Sandbox
from hunt.make import graded, spread

KINDS = {
    "value": "a number, date or text in an answer comes out wrong for some inputs",
    "limit": "a boundary, a minimum, a maximum or an empty case is handled the wrong way",
    "state": "something is not saved, not updated, counted twice or left behind after a later step",
    "selection": "a filter, a search, an order or a page returns the wrong items",
    "refusal": "a request that should be refused is accepted, or gets another status than the one asked for",
}
SYSTEM = f'''You prepare an exam for code reviewers. You get a small web service that works, and you put exactly one ordinary bug in it.
Make it the mistake a competent developer in a hurry really makes: a comparison that is off by one, a case that one branch forgot, a value taken from the wrong place. It must look like ordinary code. No comment, name or message may hint at it, and nothing else in the file may change, so do not tidy up. Keep it about correctness, not security.
It must be a bug nobody can defend: the customer's request states or plainly implies the right behaviour, and yours does something else. It must not show in the plainest use, only when somebody uses that part properly.
Then prove it in one test file. Functions named test_normal_* show that plain use still works. They pass before and after your change. One function, test_bug, checks the promise you broke: it passes on the service as you got it and fails on yours with a failed assert.
{TESTS}
If this kind of bug makes no sense in this service, choose the kind that fits best from the list you are given.
Answer with exactly:
<kind>the kind</kind>
<why>one sentence: the route, the input, what it should do according to the request, what it does</why>
<file path="app.py">
...the whole changed file...
</file>
<file path="test_app.py">
...
</file>'''


def part(text: str, tag: str) -> str:
    m = re.search(rf"<{tag}>\n?(.*?)\n?</{tag.split()[0]}>", text, re.S)
    return m[1] if m else ""


def verdict(box, before: str, after: str, tests: str) -> str:
    """Empty when the bug is proven."""
    was, now = (box.run({"app.py": code}, tests) for code in (before, after))
    names = set(was["tests"])
    if not was["boots"] or not now["boots"] or names != set(now["tests"]) or "test_bug" not in names or not any(n.startswith("test_normal") for n in names):
        return f"The service must start and the same tests must run on both. Before: {was}. After: {now}."[:3000]
    if failed := {n: e for n, e in was["tests"].items() if e}:
        return f"These fail on the service as it was, and all must pass there: {failed}"[:3000]
    if failed := {n: e for n, e in now["tests"].items() if e and n != "test_bug"}:
        return f"Your change broke ordinary use: {failed}"[:3000]
    err = now["tests"]["test_bug"]
    if not err:
        return "test_bug passes on your version, so the bug is not there or the test does not reach it."
    return "" if "AssertionError" in err else f"test_bug crashed instead of failing an assert: {err}"[:3000]


def changed(before: str, after: str) -> list[int]:
    """The lines of the new file that the change touched."""
    ops = difflib.SequenceMatcher(None, before.splitlines(), after.splitlines(), autojunk=False).get_opcodes()
    return sorted({n for tag, _, _, a, b in ops if tag != "equal" for n in range(a + 1, max(b, a + 1) + 1)})


def plant(model, box, x: dict, ask: str, kind: str) -> dict | None:
    prompt = f"# Kinds\n" + "\n".join(f"- {k}: {v}" for k, v in KINDS.items()) + f"\n\nWanted here: {kind}\n\n# What the customer asked for\n{ask}\n\n# app.py\n{x['code']}"
    note = ""
    for _ in range(3):
        try:
            text = model(SYSTEM, prompt + note).text
        except ModelError as e:  # a refusal is an answer: this service stays as it was
            print("no bug planted:", str(e)[:120], flush=True)
            return None
        code, tests, got = part(text, 'file path="app.py"'), part(text, 'file path="test_app.py"'), part(text, "kind").strip()
        if code and tests and got in KINDS:
            wrong = verdict(box, x["code"], code, tests)
            if not wrong and len(changed(x["code"], code)) > 12:
                wrong = "You changed more than 12 lines. Change only what the bug needs."
            if not wrong:
                return {**x, "code": code, "bug": got, "lines": changed(x["code"], code), "why": part(text, "why").strip(), "proof": tests, "before": x["code"]}
        else:
            wrong = "The answer did not have the four parts."
        note = f"\n\n# Your last answer was checked and did not pass\n{wrong}\n\nYour last test file:\n{tests}\n\nAnswer again in full."
    return None


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("out", type=Path)
    p.add_argument("--suite", default="practice", choices=["practice", "fresh"])
    p.add_argument("--count", type=int, default=60)
    p.add_argument("--bad", type=int, default=20)
    p.add_argument("--seed", type=int, default=7)
    p.add_argument("--workers", type=int, default=6)
    a = p.parse_args()
    folders = [ROOT / "runs/fresh_grades"] if a.suite == "fresh" else [ROOT / "runs/practice_grades", ROOT / "runs/a2/grades", ROOT / "runs/a2/audit2/unseen_grades"]
    suite, rng = Suite(a.suite), random.Random(a.seed)
    asks = {s.id: suite.request_for(s, "plain") for s in suite.scenarios()}
    pool = [x for x in graded(folders, set(asks)) if not x["holes"]]
    rng.shuffle(pool)
    pool = spread(pool, a.seed)[:a.count]
    assert len(pool) == a.count, len(pool)
    model, box = ClaudeCLI("claude-opus-5-6", timeout=900), Sandbox("headcount-box")
    chosen = rng.sample(range(a.count), a.count)
    kinds, done, dropped = list(KINDS), {}, 0
    with ThreadPoolExecutor(a.workers) as pool_:
        while len(done) < a.bad and chosen:
            now = [chosen.pop() for _ in range(min(a.bad - len(done), len(chosen)))]
            jobs = {i: pool_.submit(plant, model, box, pool[i], asks[pool[i]["app"]], kinds[(len(done) + n) % len(kinds)]) for n, i in enumerate(now)}
            for i, f in jobs.items():
                if got := f.result():
                    done[i] = got
                else:
                    dropped += 1
    a.out.mkdir(parents=True)
    names, key = rng.sample(range(100, 1000), a.count), {}
    for i, num in enumerate(names):
        x = done.get(i, pool[i])
        d = a.out / "pile/services" / f"svc-{num}"
        d.mkdir(parents=True)
        (d / "app.py").write_text(x["code"])
        (d / "REQUEST.md").write_text(asks[x["app"]])
        key[d.name] = {k: x[k] for k in ("app", "bug", "lines", "why", "proof", "before") if k in x}
    (a.out / "key.json").write_text(json.dumps(key, indent=1))
    print(a.count, "services,", sum("bug" in k_ for k_ in key.values()), "planted and proven,", dropped, "could not be planted,", dict(Counter(k_["bug"] for k_ in key.values() if "bug" in k_)))


if __name__ == "__main__":
    main()
