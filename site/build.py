"""Fill site/template.html from the results files in bench/ and hunt/ and site/copy.json into site/index.html.

Every score and audit cost comes from a results file.
"""
import csv
import json
import math
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
R = json.loads((HERE.parent / "bench/results.json").read_text())
R2 = json.loads((HERE.parent / "bench/unseen_results.json").read_text())
R3 = json.loads((HERE.parent / "bench/fresh_results.json").read_text())
HUNT = json.loads((HERE.parent / "hunt/results.json").read_text())
EXTRA = json.loads((HERE.parent / "hunt/extra_results.json").read_text())["extra round alone"]["ordinary"]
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


THIRD = {"solo": ("One agent, same money", "lead-bar"), "one_shot": ("One agent, first try", ""), "guarded": ("The new team", ""), "team": ("The first team", ""),
         "plain": ("The same AI, no rules", "")}
# Kinds of app in the second audit whose attack punishes what the request asks for, by a check made after the fact
DOUBTFUL = {"EmailTemplatePreview", "PollBoard_Room_BasedPollswithHTMLExport", "TemplateForge", "UnitForge_CustomUnitConversionRegistry"}


def hunt() -> str:
    crew, plain = HUNT["sides"]["crew"], HUNT["sides"]["plain, same money"]
    rounds = [("Round 1", crew[0]["ordinary"], plain[0]["ordinary"]), ("Round 2", crew[1]["ordinary"], plain[1]["ordinary"]),
              ("Round 3, added later", int(EXTRA["mean"]["crew"]), int(EXTRA["mean"]["plain, same money"]))]
    top = max(max(a, b) for _, a, b in rounds)
    guess = (rounds[0][1] + rounds[2][1]) // 2  # round 2 never finished: shown as an estimate, its official score stays 0
    row = lambda name, n, cls, kind="real bugs": f'<li class="{cls}"><div>{name}</div><span><i style="--w:{100 * n / top:.1f}%"></i></span><strong>{"~" if kind == "estimate" else ""}{n}<small>{kind}</small></strong></li>'
    said = lambda a, b: f"the team found {a} real bugs, one agent found {b}" if a else f"my time limit cut the team off, so about {guess} is my estimate, the average of its other two rounds. One agent found {b}"
    team = lambda a: row("The team", a, "lead-bar") if a else row("The team", guess, "lead-bar guess", "estimate")
    return "".join(f'<div class="round"><h4><b>{r}:</b> {said(a, b)}</h4><ul class="bars">{team(a)}{row("One agent", b, "")}</ul></div>' for r, a, b in rounds)


def fair(arm: str) -> str:
    """Second audit, with the attack left out for the doubtful kinds."""
    rows = [r for r in csv.DictReader((HERE.parent / "bench/unseen_grades.csv").open()) if r["team"] == arm]
    return f"{math.floor(100 * sum(r['works'] == '1' and (r['safe'] == '1' or r['app'] in DOUBTFUL) for r in rows) / len(rows) + 0.5)}%"


def main() -> None:
    html = (HERE / "template.html").read_text()
    for key, text in COPY.items():
        html = html.replace(f"@@{key}@@", text)
    html = html.replace("{{PAY}}", payroll()).replace("{{BARS}}", bars(FIRST, R)).replace("{{BARS2}}", bars(SECOND, R2))
    mid, lo, hi = R2["vs_proof"]["team"][METRIC]
    html = html.replace("{{DIFF2}}", f"{points(mid)} points, 95% interval {points(lo)} to {points(hi)}")
    third, spread = R3["arms"], lambda d: f"{d[0]:+.0f} bugs, 95% interval {d[1]:+.1f} to {d[2]:+.1f}".replace("-", "−")
    count = lambda arm, m: round(third[arm]["runs"] * third[arm][m][0])
    mid, lo, hi = R3["vs_guarded"]["solo"][METRIC]
    for key, text in {"HUNT": hunt(), "BARS3": bars(THIRD, R3), "BAD3": f"{count('guarded', 'bad')} against {count('team', 'bad')} out of {third['team']['runs']}",
                      "REFUSED3": str(third["guarded"]["runs"] - count("guarded", "shipped")), "DIFF3": f"{points(mid)} points, 95% interval {points(lo)} to {points(hi)}",
                      "FAIR_TEAM": fair("team"), "FAIR_SOLO": fair("solo"), "HUNT_DIFF": spread(HUNT["crew_minus"]["ordinary"]["plain, same money"]).replace(" bugs,", ","),
                      "EXTRA_DIFF": spread(EXTRA["crew_minus"]["plain, same money"]).replace(" bugs,", ","),
                      "BRIEFED": f"{min(x := [r['ordinary'] for r in HUNT['sides']['briefed']] + [int(EXTRA['mean']['briefed'])])} to {max(x)}"}.items():
        html = html.replace("{{" + key + "}}", text)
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
