"""headcount build request.md --out my-app     hire a team, get an app
headcount replay my-app/log.jsonl            watch what they said to each other"""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

from .llm import AnthropicAPI, ClaudeCLI
from .log import EventLog
from .sandbox import Sandbox, safe
from .team import FULL_TEAM, Company


def line(e: dict) -> str | None:
    kind = e["type"]
    if kind == "ticket":
        return f"pm         ticket for {e['owner']}: {e['title']}"
    if kind == "reply":
        return f"{e['role']:10} worked {e['secs']:.0f}s, {e['tokens_out']} tokens, ${e['cost']:.4f}"
    if kind == "message":
        return f"{e['sender']:10} -> {e['to']}: {' '.join(e['text'].split())[:160]}"
    if kind == "commit":
        return f"{e['role']:10} commits {e['path']} ({e['lines']} lines)"
    if kind == "check":
        tests = e["report"]["tests"]
        return f"sandbox    {sum(not v for v in tests.values())}/{len(tests)} tests pass" if e["report"]["boots"] else "sandbox    app does not start"
    if kind == "verdict":
        return f"reviewer   {'approves' if e['approved'] else 'asks for changes'}"
    if kind == "ticket_status":
        return f"---------- {e['status']} (${e['spent']:.4f} spent)"
    if kind in ("blocked_write", "out_of_budget", "out_of_rounds"):
        return f"!          {kind.replace('_', ' ')} {e.get('path', '')}"
    return None


class LiveLog(EventLog):
    def append(self, type: str, **data) -> dict:
        event = super().append(type, **data)
        if text := line(event):
            print(text, flush=True)
        return event


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="headcount", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("request", type=Path)
    b.add_argument("--out", type=Path, required=True)
    b.add_argument("--team", default=",".join([*FULL_TEAM, "frontend"]))
    b.add_argument("--model", default="claude-haiku-5-5")
    b.add_argument("--api", nargs=2, type=float, metavar=("IN", "OUT"),
                   help="use the Anthropic API instead of Claude Code, with your model's list price per million tokens")
    b.add_argument("--budget", type=float, default=1.0, help="US dollars at list price")
    b.add_argument("--base", type=Path, help="folder of an existing app this request changes")
    b.add_argument("--deploy", help="shell command to run in the app folder, only if the reviewer approved")
    r = sub.add_parser("replay")
    r.add_argument("log", type=Path)
    a = p.parse_args(argv)

    if a.cmd == "replay":
        for event in EventLog(a.log).events:  # raises if anyone edited the log
            if text := line(event):
                print(text)
        return 0

    model = AnthropicAPI(a.model, *a.api) if a.api else ClaudeCLI(a.model)
    company = Company(LiveLog(a.out / "log.jsonl"), model, Sandbox("headcount-box"), tuple(a.team.split(",")), a.budget)
    base = None
    if a.base:  # hidden files stay out: .env must never reach a prompt
        names = [f.relative_to(a.base) for f in sorted(a.base.rglob("*")) if f.is_file()]
        base = {str(n): (a.base / n).read_text() for n in names if not any(part.startswith(".") for part in n.parts)}
        if not base:
            p.error(f"no files in {a.base}")
    files = company.run(a.request.read_text(), base)
    for path, text in files.items():
        dest = a.out / "app" / safe(path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(text)
    done = any(e["status"] == "done" for e in company.log.of("ticket_status"))
    print(f"{'approved' if done else 'NOT approved: best version kept'}, ${company.spent:.4f}, {a.out / 'app'}")
    if done and a.deploy:
        return subprocess.run(a.deploy, shell=True, cwd=a.out / "app").returncode
    return 0 if done else 1


if __name__ == "__main__":
    sys.exit(main())
