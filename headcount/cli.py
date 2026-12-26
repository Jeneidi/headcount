"""headcount build request.md --out my-app     hire a team, get an app
headcount replay my-app/log.jsonl            watch what they said to each other"""
from __future__ import annotations

import argparse
import subprocess
import sys
import tempfile
from pathlib import Path

from .llm import AnthropicAPI, ClaudeCLI
from .log import EventLog
from .roles import ROLES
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
        return f"verdict    {'approved' if e['approved'] else 'changes needed'}"
    if kind == "claims":
        return f"sandbox    {len(e['proven'])} of the auditor's {len(e['proven']) + len(e['thrown_out'])} claims proven"
    if kind == "ticket_status":
        return f"---------- {e['status']} (${e['spent']:.4f} spent)"
    if kind == "deploy":
        return f"---------- {'deployed' if e['exit_code'] == 0 else 'deploy failed'}"
    if kind in ("blocked_write", "out_of_budget", "out_of_rounds"):
        return f"!          {kind.replace('_', ' ')} {e.get('path', '')}"
    return None


def plain(text: object) -> str:
    """A model's words can hold codes that clear or repaint a terminal. Nothing but visible text goes on the screen."""
    return "".join(c if c.isprintable() else "?" for c in str(text))


class LiveLog(EventLog):
    def append(self, type: str, **data) -> dict:
        event = super().append(type, **data)
        if text := line(event):
            print(plain(text), flush=True)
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
    b.add_argument("--deploy", help="shell command to run in a fresh copy of the app, only if the reviewer approved")
    r = sub.add_parser("replay")
    r.add_argument("log", type=Path)
    a = p.parse_args(argv)

    if a.cmd == "replay":
        if not a.log.is_file():
            p.error(f"no log at {a.log}")
        for event in EventLog(a.log).events:  # raises if anyone edited the log
            if text := line(event):
                print(plain(text))
        return 0

    team = tuple(a.team.split(","))
    if strangers := set(team) - set(ROLES):
        p.error(f"no such role: {', '.join(sorted(strangers))}")
    if a.deploy and not {"reviewer", "auditor"} & set(team):
        p.error("--deploy needs a reviewer or an auditor on the team")
    model = AnthropicAPI(a.model, *a.api) if a.api else ClaudeCLI(a.model)
    log = a.out / "log.jsonl"
    if log.is_symlink() or (log.exists() and log.stat().st_nlink > 1):
        p.error(f"{log} is a link")
    try:
        company = Company(LiveLog(log), model, Sandbox("headcount-box"), team, a.budget)
    except ValueError as e:
        p.error(str(e))
    base, binary = None, {}
    if a.base:  # hidden files stay out: .env must never reach a prompt
        names = [f.relative_to(a.base) for f in sorted(a.base.rglob("*")) if f.is_file() or f.is_symlink()]
        base = {}
        for n in (n for n in names if not any(part.startswith(".") for part in n.parts)):
            if (a.base / n).is_symlink() or (a.base / n).stat().st_nlink > 1:  # it may be a file from somewhere else, such as a key
                p.error(f"{a.base / n} is a link. Copy the file in, so that nothing from outside the folder reaches a prompt")
            data = (a.base / n).read_bytes()
            try:
                base[n.as_posix()] = data.decode()
            except UnicodeDecodeError:  # fonts and images: no agent sees them, they are copied over as they are
                if b"\0" not in data or n.suffix in (".py", ".js", ".html", ".css", ".json", ".sh"):
                    p.error(f"{a.base / n} looks like text but is not UTF-8, so no agent could review it. Convert it first")
                binary[n.as_posix()] = data
                print(plain(f"!          no agent reviews {n}"))
        if not base:
            p.error(f"no files in {a.base}")
    try:
        files = company.run(a.request.read_text(), base, binary)
    except ValueError as e:
        p.error(str(e))
    def write(folder: Path) -> None:
        for path, data in {**binary, **{name: text.encode() for name, text in files.items()}}.items():
            dest = folder / safe(path)
            if link := next((d for d in dest.parents if (d == folder or folder in d.parents) and d.is_symlink()), None):
                p.error(f"{link} is a link, so the app would land outside {folder}")
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.unlink(missing_ok=True)  # a link left there must not carry the new text to the file it points at
            dest.write_bytes(data)

    done = company.approved
    place = a.out / ("app" if done or not {"reviewer", "auditor"} & set(team) else "rejected")  # a rejected app never lands where a finished one would
    write(place)
    print(f"{'approved' if done else 'NOT approved: this is a draft, do not use it'}, ${company.spent:.4f}, {place}")
    if done and a.deploy:
        with tempfile.TemporaryDirectory() as fresh:  # only what this build made, whatever else is lying in out/app
            write(Path(fresh) / "app")
            code = subprocess.run(a.deploy, shell=True, cwd=Path(fresh) / "app").returncode
        company.log.append("deploy", command=a.deploy, exit_code=code)
        return code
    return 0 if done else 1


if __name__ == "__main__":
    sys.exit(main())
