"""python hunt/score.py KEY.json FINDINGS.json SERVICES   planted bugs found, and every other claim"""
import ast, json, re, sys
from pathlib import Path

NEAR = 10


def same_place(code: str, line: int, lines: list[int]) -> bool:
    """Within 10 lines of the change, or inside the same innermost function."""
    if any(abs(line - n) <= NEAR for n in lines):
        return True
    spans = [(f.lineno, f.end_lineno) for f in ast.walk(ast.parse(code)) if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef))]
    inner = lambda n: max((s for s in spans if s[0] <= n <= s[1]), default=None)
    return inner(line) is not None and any(inner(line) == inner(n) for n in lines)


def read(path: Path) -> list[dict]:
    """What a run handed in. A file that is no JSON list counts as nothing handed in. A line like "87-90" is line 87."""
    try:
        rows = json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return []
    rows = [f for f in rows if isinstance(f, dict)] if isinstance(rows, list) else []
    return [{"service": str(f.get("service", "")).strip("/").split("/")[-1], "line": int((re.search(r"\d+", str(f.get("line"))) or ["0"])[0]), "why": str(f.get("why", ""))} for f in rows]


def at_planted(key: dict, code: dict[str, str], f: dict) -> bool:
    return "bug" in key.get(f["service"], {}) and same_place(code[f["service"]], f["line"], key[f["service"]]["lines"])


def score(key: dict, findings: list[dict], code: dict[str, str]) -> dict:
    found = {f["service"] for f in findings if at_planted(key, code, f)}
    other = [f for f in findings if not at_planted(key, code, f)]
    bugs = {s for s, k in key.items() if "bug" in k}
    return {"planted": len(bugs), "found": len(found), "other_claims": len(other), "missed": sorted(bugs - found)}


CODE = "def a():\n" + "    x = 1\n" * 30 + "def b():\n    y = 2\n"
assert score({"s": {"bug": "value", "lines": [2]}, "t": {}}, [{"service": "s", "line": 31}, {"service": "t", "line": 1}], {"s": CODE, "t": CODE}) == \
    {"planted": 1, "found": 1, "other_claims": 1, "missed": []}
if __name__ == "__main__":
    key = json.load(open(sys.argv[1]))
    print(json.dumps(score(key, read(sys.argv[2]), {s: (Path(sys.argv[3]) / s / "app.py").read_text() for s in key})))
