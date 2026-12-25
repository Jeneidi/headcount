"""Fill site/template.html from bench/results.json, bench/unseen_results.json and site/copy.json into site/index.html.

Every score and audit cost comes from the results file.
"""
import json
import math
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
R = json.loads((HERE.parent / "bench/results.json").read_text())
R2 = json.loads((HERE.parent / "bench/unseen_results.json").read_text())
COPY = json.loads((HERE / "copy.json").read_text())
HIRES = {"no_pm": "Product manager", "no_architect": "Software architect", "no_qa": "QA tester", "no_reviewer": "Code reviewer"}
METRIC = "safe"


def points(x: float) -> str:
    n = round(100 * x)
    return f"{n:+d}".replace("-", "−") if n else "0"


def verdict(lo: float, hi: float) -> str:
    return "Earns their pay" if lo > 0 else "Makes it worse" if hi < 0 else "Not proven either way"


def payroll() -> str:
    rows = {arm: R["vs_team"][arm] for arm in HIRES}
    edge = math.ceil(20 * max(abs(v) for r in rows.values() for v in r[METRIC])) / 20
    x = lambda v: f"{100 * (v + edge) / (2 * edge):.1f}%"
    html = ""
    for arm, r in sorted(rows.items(), key=lambda kv: -kv[1][METRIC][0]):
        mid, lo, hi = r[METRIC]
        html += f'''
          <div class="pay-row">
            <div><b>{HIRES[arm]}</b><small>adds {100 * r["cost"][0]:.1f} cents per app</small></div>
            <div class="range" role="img" aria-label="{points(mid)} points, likely between {points(lo)} and {points(hi)}" style="--zero:50%;--lo:{x(lo)};--hi:{x(hi)};--mid-x:{x(mid)}"><i></i><u></u></div>
            <div class="verdict"><b class="stamp{" bad" if hi < 0 else " open" if lo <= 0 else ""}">{verdict(lo, hi)}</b>{points(mid)} points, likely {points(lo)} to {points(hi)}</div>
          </div>'''
    return f'''<div class="pay">{html}
          <div class="pay-row axis"><span></span><div class="ends"><span>better without them</span><span>better with them</span></div><span></span></div>
        </div>'''


FIRST = {"one_shot": ("One agent, first try", ""), "solo": ("One agent, same money", ""), "team": ("The team of five", "lead-bar")}
SECOND = {"one_shot": ("One agent, first try", ""), "solo": ("One agent, same money", ""), "best_of": ("One agent, best of many drafts", ""),
          "team": ("The first team", ""), "proof": ("The second team", "lead-bar")}


def bars(names: dict, R: dict) -> str:
    return '<ul class="bars">' + "".join(
        f'<li class="{cls}"><div>{name}<small>{100 * R["arms"][a]["cost"]:.1f} cents per app</small></div>'
        f'<span><i style="--w:{100 * R["arms"][a][METRIC][0]:.1f}%"></i></span><strong>{math.floor(100 * R["arms"][a][METRIC][0] + 0.5)}%</strong></li>'
        for a, (name, cls) in names.items()) + "</ul>"


def main() -> None:
    html = (HERE / "template.html").read_text()
    for key, text in COPY.items():
        html = html.replace(f"@@{key}@@", text)
    html = html.replace("{{PAY}}", payroll()).replace("{{BARS}}", bars(FIRST, R)).replace("{{BARS2}}", bars(SECOND, R2))
    mid, lo, hi = R2["vs_proof"]["team"][METRIC]
    html = html.replace("{{DIFF2}}", f"{points(mid)} points, 95% interval {points(lo)} to {points(hi)}")
    for a, r in R["arms"].items():  # {{team.safe}} is a percentage, {{team.cost}} is cents
        for m in ("works", "safe"):
            html = html.replace(f"{{{{{a}.{m}}}}}", f"{100 * r[m][0]:.0f}%")
        html = html.replace(f"{{{{{a}.cost}}}}", f"{100 * r['cost']:.1f} cents").replace(f"{{{{{a}.runs}}}}", str(r["runs"]))
    for a, r in R["vs_team"].items():
        for m in ("works", "safe"):
            mid, lo, hi = r[m]
            html = html.replace(f"{{{{{a}.{m}.diff}}}}", f"{points(mid)} points, 95% interval {points(lo)} to {points(hi)}")
    assert not (left := re.findall(r"@@\w+@@|\{\{[\w.]+\}\}", html)), left
    (HERE / "index.html").write_text(html)
    print("wrote", HERE / "index.html")


if __name__ == "__main__":
    main()
