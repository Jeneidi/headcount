"""Turn a run's event log into site/run.json for the replay player.

    python site/build_run.py runs/showcase/log.jsonl
"""
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from headcount.log import EventLog

NAME = {"pm": "Product manager", "architect": "Software architect", "backend": "Backend developer", "frontend": "Frontend agent",
        "qa": "QA tester", "reviewer": "Code reviewer", "sandbox": "Sandbox"}


def low(name: str) -> str:
    return name if name.startswith("QA") else name[0].lower() + name[1:]


def brief(text: str, limit: int = 260) -> str:
    text = re.sub(r"<file path=.*?</file>|<[^>]+>|[#*`|]+", " ", text, flags=re.S)
    text = " ".join(text.split())
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + " ..."


def convert(events: list[dict]) -> list[dict]:
    out, stage, cost = [], "design", 0.0
    # agents overlap, so real time comes from the log's clock with crash gaps removed
    clock, prev = 0.0, events[0]["t"]

    def add(who, head, text, full="", tone=""):
        out.append({"t": round(clock), "who": who, "head": head, "text": brief(text), "full": full, "tone": tone,
                    "stage": stage, "cost": round(cost, 4), "busy": []})

    for e in events:
        gap = e["t"] - prev
        clock, prev = clock + min(gap, e.get("secs", 0) + 60), e["t"]
        kind = e["type"]
        if kind == "reply":
            cost += e["cost"]
            if out:  # this person was working while the last step was on screen
                out[-1]["busy"].append(e["role"])
        elif kind == "ticket":
            add("pm", f"Product manager sends the {low(NAME[e['owner']])} a ticket", e["title"], e["criteria"])
        elif kind == "ticket_status":
            stage = e["status"]
            if stage == "done":
                add("", "Shipped", "Tests pass and the code reviewer approved.", tone="good")
        elif kind == "message":
            to = {"everyone": "everyone", "builders": "the developers"}.get(e["to"]) or "the " + low(NAME[e["to"]])
            if e["sender"] in ("qa", "sandbox") and e["to"] == "builders":
                add(e["sender"], f"{NAME[e['sender']]} sends it back", e["text"], e["text"], "bad")
            elif not (e["sender"] == "reviewer" and e["to"] == "builders"):  # already shown as the verdict
                add(e["sender"], f"{NAME[e['sender']]} to {to}", e["text"], e["text"])
        elif kind == "commit":
            add(e["role"], f"{NAME[e['role']]} hands in {e['path']}", f"{e['lines']} lines of code")
        elif kind == "check":
            tests, r = e["report"]["tests"], e["report"]
            ok = sum(not v for v in tests.values())
            lines = "\n".join(f"{'pass' if not v else 'FAIL'}  {k}" + (f"\n      {v}" if v else "") for k, v in tests.items())
            good = r["boots"] and ok == len(tests)
            add("qa", f"{ok} of {len(tests)} tests pass" if r["boots"] else "The app does not start",
                "Run in a locked box with no internet." if good else r["app_output"] if not r["boots"] else "Back to the developers.",
                lines or r["app_output"], "good" if good else "bad")
        elif kind == "verdict":
            add("reviewer", "Code reviewer approves" if e["approved"] else "Code reviewer sends it back", e["text"], e["text"],
                "good" if e["approved"] else "bad")
    return out


if __name__ == "__main__":
    rows = convert(EventLog(sys.argv[1]).events)
    dest = Path(__file__).parent / "run.json"
    dest.write_text(json.dumps(rows, ensure_ascii=False))
    print(len(rows), "steps,", dest.stat().st_size // 1024, "KB")
