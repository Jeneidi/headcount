"""python hunt/run.py plain|crew PILE   one agent straight out of the box, or the owner's full setup, on the same pile

Same model, effort and task for both. macOS's own sandbox keeps the answer key and this repo out of reach of either.
"""
import json, os, shutil, subprocess, sys, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
MODEL, EFFORT = "claude-opus-5-6[1m]", "high"  # the version with the large memory, for both
# plain: a bare model with four file and shell tools (search is grep and rg in the shell). No CLAUDE.md, memory, skills, plugins, hooks or MCP servers, no
# built-in instructions either (one line instead), and no tool that starts or messages another agent
PLAIN = ["--safe-mode", "--strict-mcp-config", "--disable-slash-commands", "--system-prompt", "You are a helpful assistant.",
         "--tools", "Bash,Read,Edit,Write", "--disallowedTools", "Bash(claude:*)", "Bash(codex:*)", "Bash(npx:*)"]
# crew: everything the owner has, except the servers that send mail, post or spend money. None of them helps to read code
CREW = ["--strict-mcp-config"]


HOME = Path.home()
TOOLS = Path(os.environ.get("HUNT_TOOLS", "/nowhere")).resolve()  # a plain Python with Flask, and ripgrep. Both sides get the same


def lock(pile: Path, plain: bool) -> str:
    """Neither side can open the answer key or this repo. The plain one cannot open the owner's files either, or start another AI."""
    chats = HOME / ".claude/projects"
    temps, notes = [*Path("/private/var/folders").glob("*/*/T")], [*chats.glob("*/memory/project_headcount.md")]
    for x in (pile, HERE, HOME, TOOLS, *temps, *notes):  # a quote in a path would end the rule early and could add one of its own
        if set(str(x)) & set('"\\\n'):
            sys.exit(f"no quotes, backslashes or line breaks in a path, please: {str(x)!r}")
    no = lambda what, paths: "".join(f'(deny {what} (subpath "{x}"))' for x in paths)
    rules = "(version 1)(allow default)" + no("file-read* file-write*", [HERE.parent, pile.parent.parent, "/private/tmp/claude-501/-Users-jeneidi-Desktop-agents"])
    # nobody reads old chats, not even the team's own from an earlier round. Memory stays, except the note on this very project
    own = "".join(c if c.isalnum() else "-" for c in str(pile))
    rules += no("file-read-data", [chats]) + f'(allow file-read-data (regex #"^{chats}/{own}"))(allow file-read-data (regex #"^{chats}/[^/]+/memory"))(allow file-read-data (literal "{chats}"))'
    rules += no("file-read-data", [*notes, HOME / "Documents/Obsidian Vault/AI Memory/project_headcount.md"])
    if plain:  # the whole home folder is shut, except the login and the folders the program keeps its own state in
        rules += no("file-read* file-read-data file-write* process-exec*", [HOME, "/usr/local/lib/node_modules", "/private/tmp/cc-socks", "/Applications/ChatGPT.app", "/Applications/Claude.app"])
        rules += f'(allow file-read-metadata (subpath "{HOME}"))'
        state = [HOME / x for x in ("Library/Keychains", ".claude/session-env", ".claude/shell-snapshots", ".claude/debug", ".claude/statsig", ".claude/todos", ".claude/cache")]
        rules += "".join(f'(allow file-read* file-read-data file-write* (subpath "{x}"))' for x in state) + f'(allow file-read* file-read-data file-write* (regex #"^{HOME}/\\.claude\\.json"))'
    # a temp folder of its own, so that no run can see what another one left behind
    rules += no("file-read-data file-write*", ["/private/tmp", "/private/var/tmp", *temps])
    rules += '(allow file-read* file-read-data file-write* (regex #"^/private/tmp/claude-[^/]+$"))'
    rules += f'(allow file-read* file-read-data file-write* (subpath "/private/tmp/claude-501/{own}"))'  # where the program keeps this run's own shell output
    return rules + f'(allow file-read* file-read-data file-write* (subpath "{pile.parent / 'tmp'}"))' + f'(allow file-read* file-read-data file-write* (subpath "{pile}"))(allow file-read-metadata (subpath "/private/tmp"))(allow file-read* file-read-data (subpath "{TOOLS}"))'


def main() -> int:
    arm, pile = sys.argv[1], Path(sys.argv[2]).resolve()
    task = Path(sys.argv[3]).read_text() if len(sys.argv) > 3 else (HERE / "TASK.md").read_text() + ("\n" + (HERE / "CREW.md").read_text() if arm == "crew" else "")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "CODEX", "ANTHROPIC"))}  # nothing of the chat that starts this
    env["PATH"] = f"{TOOLS}:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
    env["CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS"] = "0"  # or helpers still at work 10 minutes after the lead's last word are killed
    (pile.parent / "tmp").mkdir(exist_ok=True)
    env["TMPDIR"] = str(pile.parent / "tmp")
    claude = "claude"
    if arm == "plain":  # it runs from a copy, so that the installed one can be blocked for everything it starts
        claude = str(pile.parent / "model")
        subprocess.run(["cp", "-c", str(Path(shutil.which("claude")).resolve()), claude], check=True)
    cmd = ["sandbox-exec", "-p", lock(pile, arm == "plain"), claude, "-p", "--model", MODEL, "--effort", EFFORT, "--permission-mode", "bypassPermissions",
           "--no-session-persistence", "--output-format", "stream-json", "--verbose", *(PLAIN if arm == "plain" else CREW)]
    log, start = pile.parent / f"{arm}-{pile.name}.jsonl", time.time()
    with open(log, "w") as out:
        p = subprocess.Popen(cmd, stdin=subprocess.PIPE, text=True, stdout=out, stderr=subprocess.STDOUT, cwd=pile, env=env)
        p.stdin.write(task)
        p.stdin.close()
        if arm == "plain":  # once it runs, its own copy goes too, so there is nothing left on disk to start a second one from
            while '"subtype":"init"' not in log.read_text() and p.poll() is None:
                time.sleep(0.2)
            Path(claude).unlink()
        code = p.wait()
    last = next((d for d in map(json.loads, reversed([x for x in log.read_text().splitlines() if x.startswith('{"')])) if d.get("type") == "result"), {})
    print(json.dumps({"arm": arm, "pile": pile.name, "exit": code, "minutes": round((time.time() - start) / 60, 1), "turns": last.get("num_turns"),
                      "usd": last.get("total_cost_usd"), "wrote": (pile / "findings.json").exists(),
                      "error": str(last.get("result"))[:300] if code or last.get("is_error") else ""}))
    return code


if __name__ == "__main__":
    sys.exit(main())
