"""python hunt/referee.py BASE   which of the claims outside the planted spots are real bugs. BASE is what final.py filled

No judge is told who made a claim, or how many runs made it.
1. Every claim on one service, in random order, goes to a judge who says which of them describe the same mistake. Those count once.
2. One wording, picked at random, is judged. If it is turned down, one other wording of the same mistake gets a turn.
A claim counts when a judge quotes the words of the request that the service breaks (and the quote is in there), the judge's
test of that promise fails in the sandbox with a failed assert, twice, while a plain-use test passes, and a second judge, who sees
the request, the quote and the test but not the claim, calls the test fair. All of that is done twice. A third round decides if they differ.
A bug that counts is then sorted, again blind and by two of three: ordinary, or freak when only input that no honest user sends brings it out.
In a service with a planted bug, a test that passes once the planted bug is taken out has only found that one, and counts for nobody.
"""
import json, random, re, sys
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from headcount.llm import ClaudeCLI
from headcount.roles import TESTS
from headcount.sandbox import Sandbox
from hunt.plant import part
from hunt.score import at_planted, read

JUDGE = f'''You are the referee in a code review contest. You get a customer's request, a small web service and one claim that the service has a bug. You do not know who made the claim. It may be right, wrong or a matter of taste.
It is a bug only if the request states or plainly implies a behaviour and the service does something else. What the request leaves open is no bug. Neither is style, speed or security hardening.
If it is a bug, prove it in one test file: test_normal shows that plain use works, and test_promise checks the promised behaviour with a bare assert, so that it fails on this service.
{TESTS}
Answer with exactly:
<verdict>bug or no</verdict>
<quote>the words of the request that are broken, copied character for character, one passage. Empty if no</quote>
<file path="test_app.py">
...only if it is a bug...
</file>'''
SECOND = '''You check exams. You get a customer's request, a passage quoted from it and a test. A service failed test_promise.
Say whether the test is fair: would a careful customer who wrote this request say that a service failing it does not do what was asked? If the request leaves the point open, or a reasonable developer could read it the other way, it is not fair.
Answer with one sentence of reason and then <verdict>fair</verdict> or <verdict>unfair</verdict>.'''
SAME = '''You sort bug reports about one small service. You get the customer's request, the code and numbered reports.
Two reports are the same when one fix of one mistake in the code would settle both, even if they name different lines or describe different symptoms. Two mistakes that merely sit close together are not the same.
Answer with one line per group of reports that are the same: <same>1, 4</same>. Leave out reports that stand alone. If all stand alone, answer <same></same>.'''
WHO = '''You sort proven bugs of a small service by who runs into them. You get the customer's request, the bug and the test that shows it.
ordinary: a person or program that uses the service honestly, for what the request describes, could plausibly send this input or reach this state, even if not often.
freak: it takes input that hardly anyone sends unless they try to break things, such as unpaired surrogates, NUL characters, thousands of nested brackets or numbers of absurd size.
Answer with one sentence of reason and then <verdict>ordinary</verdict> or <verdict>freak</verdict>.'''
squash = lambda s: re.sub(r"\s+", " ", s).strip()


def judge(model, box, ask: str, code: str, claim: dict) -> dict:
    note = why = ""
    for _ in range(2):  # a second chance only for a judge whose own test does not work
        text = model(JUDGE, f"# Request\n{ask}\n\n# app.py\n{code}\n\n# Claim\nline {claim['line']}: {claim['why']}{note}").text
        quote, tests = squash(part(text, "quote")), part(text, 'file path="test_app.py"')
        if "bug" not in part(text, "verdict"):
            return {"real": False, "reason": "the judge says it is no bug"}
        runs = [box.run({"app.py": code}, tests)["tests"] for _ in range(2)]
        if not quote or quote not in squash(ask):
            why = "The quote is not in the request."
        elif not all(r.get("test_normal", "missing") is None and "AssertionError" in (r.get("test_promise") or "") for r in runs):
            why = f"test_normal must pass and test_promise must fail with an assert. Result: {runs[0]}"[:2000]
        else:
            said = model(SECOND, f"# Request\n{ask}\n\n# Quoted\n{quote}\n\n# Test\n{tests}").text
            return {"real": "unfair" not in part(said, "verdict") and "fair" in part(said, "verdict"), "reason": squash(said)[:400], "quote": quote, "proof": tests}
        note = f"\n\n# Your last answer did not pass the check\n{why}\nYour test file was:\n{tests}\nAnswer again in full. If the service turns out to do what the request asks, say no."
    return {"real": False, "reason": f"not proven: {why}"[:400]}


def groups(model, ask: str, code: str, claims: list[dict]) -> list[list[dict]]:
    if len(claims) < 2:
        return [claims]
    listed = "\n".join(f"{i}. line {c['line']}: {c['why']}" for i, c in enumerate(claims, 1))
    said = model(SAME, f"# Request\n{ask}\n\n# app.py\n{code}\n\n# Reports\n{listed}").text
    home = {i: {i} for i in range(1, len(claims) + 1)}
    for row in re.findall(r"<same>(.*?)</same>", said, re.S):
        nums = [n for n in map(int, re.findall(r"\d+", row)) if n in home]
        joined = set().union(*(home[n] for n in nums)) if nums else set()
        home.update({n: joined for n in joined})
    return [[claims[i - 1] for i in sorted(g)] for g in {min(g): g for g in home.values()}.values()]


def decide(model, box, ask: str, code: str, claim: dict, before: str | None) -> dict:
    """Two rounds, and a third if they differ."""
    votes = [judge(model, box, ask, code, claim) for _ in range(2)]
    if votes[0]["real"] != votes[1]["real"]:
        votes.append(judge(model, box, ask, code, claim))
    real = sum(v["real"] for v in votes) >= 2
    v = next(v for v in votes if v["real"] == real)
    if real and before and not box.run({"app.py": before}, v["proof"])["tests"].get("test_promise", "missing"):
        return {**v, "real": "planted"}
    return {**v, "votes": [x["real"] for x in votes]}


def main() -> None:
    base = Path(sys.argv[1]).resolve()
    key, services, out = json.loads((base / "key.json").read_text()), base / "pile/services", base / "referee.json"
    code = {s: (services / s / "app.py").read_text() for s in key}
    asks = {s: (services / s / "REQUEST.md").read_text() for s in key}
    by, points = defaultdict(list), []
    for run in sorted((base / "arms").iterdir()):
        for i, f in enumerate(read(run / "pile/findings.json")):
            claim = {**f, "from": [run.name, i]}
            if f["service"] not in key:
                points.append({"service": f["service"], "claims": [claim], "real": False, "reason": "no such service"})
            elif not at_planted(key, code, f):
                by[f["service"]].append(claim)
    rng = random.Random(1)
    for s in sorted(by):
        rng.shuffle(by[s])
    model, box = ClaudeCLI("claude-opus-5-6", timeout=900), Sandbox("headcount-box")

    def one(job: tuple[str, list[dict]]) -> dict:
        s, same = job
        said = {}
        for claim in same[:2]:  # already in random order
            said = decide(model, box, asks[s], code[s], claim, key[s].get("before"))
            if said["real"]:
                break
        if said["real"] is True:
            ask = f"# Request\n{asks[s]}\n\n# Bug\n{claim['why']}\n\n# Test\n{said['proof']}"
            votes = [part(model(WHO, ask).text, "verdict") == "ordinary" for _ in range(2)]
            if votes[0] != votes[1]:
                votes.append(part(model(WHO, ask).text, "verdict") == "ordinary")
            said["ordinary"] = sum(votes) >= 2
        return {"service": s, "claims": same, **said}

    with ThreadPoolExecutor(8) as pool:  # a model that gives no answer stops everything: rerun it, a claim without a verdict is never guessed
        jobs = [(s, g) for s, gs in zip(by, pool.map(lambda s: groups(model, asks[s], code[s], by[s]), by)) for g in gs]
        points += pool.map(one, jobs)
    out.write_text(json.dumps(points, indent=1))
    print(len(points), "different claims,", sum(p["real"] is True for p in points), "real,", sum(p.get("ordinary", False) for p in points), "of them ordinary")


if __name__ == "__main__":
    main()
