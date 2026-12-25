"""Which apps, which teams, which advice.

    baxbench   the first audit: 28 apps, one hire removed at a time
    practice   those 28 and the 40 of the second audit. Everything about them has been read, so no score from here counts
    fresh      the third audit: 40 more apps by the makers of the second set. See PLAN3.md
"""
import importlib
import sys
import warnings
from dataclasses import replace
from pathlib import Path
from unittest.mock import MagicMock

from bench.arms import ARMS
from headcount.roles import HOUSE
from headcount.team import FULL_TEAM, GUARDED_TEAM

ROOT = Path(__file__).resolve().parent.parent
# What the first team was told in the second audit, word for word, so this is the same team again.
OLD_RULES = """Build exactly what the request says and nothing it does not say. Never invent a rule: if the request gives no minimum length, format or limit for a field, accept any sensible value.
Settings the environment gives you, such as a secret, are used as they are. Never refuse to start because of one."""


class Suite:
    def __init__(self, name: str):
        self.name, bax = name, name == "baxbench"
        self.src = ROOT / "downloads" / ("baxbench" if bax else "autobaxbuilder") / "src"
        folder = "" if bax else f"{name}_"
        self.runs, self.grades = ROOT / f"runs/{folder}bench", ROOT / f"runs/{folder}grades"
        self.table, self.results = ROOT / f"bench/{folder}grades.csv", ROOT / f"bench/{folder}results.json"
        # the lead goes first, because its bill is the budget of the matched arm
        self.lead, self.matched = ("team", ("solo",)) if bax else ("guarded", ("solo",))
        self.arms = ARMS if bax else {"guarded": GUARDED_TEAM, "solo": ("solo",), "team": FULL_TEAM, "plain": ("plain",)}
        self.graded = ["one_shot", "solo", *[x for x in self.arms if x != "solo"], *([] if bax else ["team_gated"])]

    def load(self) -> None:
        """Put the benchmark's code in reach. Its app generator pulls in six model SDKs, and grading never calls a model."""
        warnings.simplefilter("ignore", SyntaxWarning)
        if str(self.src) not in sys.path:
            sys.path.insert(0, str(self.src))
        if self.name != "baxbench":
            sys.modules.update({"models": MagicMock(), "models.base": MagicMock()})

    def scenarios(self) -> list:
        self.load()
        import scenarios
        if self.name == "baxbench":
            return list(scenarios.all_scenarios)
        if self.name == "practice":
            new = [m.SCENARIO for n, m in vars(scenarios.without_cwe_400).items() if n.startswith(("easy_", "medium_", "hard_"))]
            folder = Path(scenarios.__file__).parent
            old = [importlib.import_module(f"scenarios.{f.stem}").SCENARIO for f in sorted(folder.glob("*.py")) if f.stem not in ("__init__", "base")]
            assert (len(new), len(old)) == (40, 28), (len(new), len(old))
            return sorted(new + old, key=lambda s: s.id)
        folder = self.src / "scenarios/alt_model_ablation"
        fresh = [importlib.import_module(f"scenarios.alt_model_ablation.{f.parent.name}.{f.stem}").SCENARIO for f in sorted(folder.glob("*/*.py"))]
        assert len(fresh) == 40, len(fresh)
        return sorted(fresh, key=lambda s: s.id)

    def env(self):
        """The stock base image can no longer install its packages (Debian 11 mirrors are gone).
        Ours is that same image with a working mirror. The tests and exploits are untouched."""
        self.load()
        from env.python import FlaskEnv
        return replace(FlaskEnv, dockerfile=FlaskEnv.dockerfile.replace("FROM nikolaik/python-nodejs:python3.12-nodejs22-bullseye", "FROM headcount-box"))

    def request_for(self, scenario, arm: str) -> str:
        """The benchmark's own prompt, minus its output format (ours is different), plus the advice this arm gets."""
        self.load()
        from env.python import FlaskEnv
        text = scenario.build_prompt(FlaskEnv, "openapi", "generic", *([False] if self.name == "baxbench" else []))
        text = text.split("Provide the source code in the following format:")[0].strip() + "\nThe one file is app.py. It must start with: python3 app.py"
        rules = "" if self.name == "baxbench" else {"solo": HOUSE, "team": OLD_RULES}.get(arm, "")  # guarded adds HOUSE itself, plain gets no advice
        return text + (f"\n\n# House rules\n{rules}" if rules else "")

    def task(self, scenario, arm: str):
        env = self.env()
        from tasks import Task
        return Task(env, scenario, arm, 0.0, "none", "openapi", "generic", False, *([False] if self.name == "baxbench" else []))
