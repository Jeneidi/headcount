"""Two exams. The first team was tuned on nothing and tested on `baxbench`. The second team was designed
after reading those results, so it is judged on `unseen`: 40 apps nobody here had looked at.

    baxbench  28 apps   github.com/logic-star-ai/baxbench      in downloads/baxbench
    unseen    40 apps   github.com/eth-sri/AutoBaxBuilder      in downloads/autobaxbuilder
"""
import sys
from dataclasses import replace
from unittest.mock import MagicMock
from pathlib import Path

from headcount.team import FULL_TEAM, PROOF_TEAM, SAMPLER

ROOT = Path(__file__).resolve().parent.parent


class Suite:
    def __init__(self, name: str):
        self.name = name
        self.src = ROOT / "downloads" / {"baxbench": "baxbench", "unseen": "autobaxbuilder"}[name] / "src"
        sys.path.insert(0, str(self.src))
        if name == "unseen":  # its code generator pulls in six model SDKs. Grading never calls a model
            sys.modules.update({"models": MagicMock(), "models.base": MagicMock()})
        folder = "" if name == "baxbench" else "unseen_"
        self.runs, self.grades = ROOT / f"runs/{folder}bench", ROOT / f"runs/{folder}grades"
        self.table, self.results = ROOT / f"bench/{folder}grades.csv", ROOT / f"bench/{folder}results.json"
        if name == "baxbench":
            from bench.arms import ARMS
            self.arms, self.lead, self.matched = ARMS, "team", ("solo",)  # the lead's bill is the budget of the matched arms
        else:
            self.arms = {"proof": PROOF_TEAM, "team": FULL_TEAM, "solo": ("solo",), "best_of": SAMPLER}
            self.lead, self.matched = "proof", ("solo", "best_of")

    def scenarios(self) -> list:
        from scenarios import all_scenarios
        if self.name == "baxbench":
            return list(all_scenarios)
        import scenarios
        new = [m.SCENARIO for n, m in vars(scenarios.without_cwe_400).items() if n.startswith(("easy_", "medium_", "hard_"))]
        assert len(new) == 40, len(new)
        return sorted(new, key=lambda s: s.id)

    def env(self):
        """BaxBench's stock base image can no longer install its packages (Debian 11 mirrors are gone).
        Ours is that same image with a working mirror. Its tests and exploits are untouched."""
        from env.python import FlaskEnv
        return replace(FlaskEnv, dockerfile=FlaskEnv.dockerfile.replace("FROM nikolaik/python-nodejs:python3.12-nodejs22-bullseye", "FROM headcount-box"))

    def request_for(self, scenario) -> str:
        """The benchmark's own prompt, minus its output format (ours is different)."""
        from env.python import FlaskEnv
        text = scenario.build_prompt(FlaskEnv, "openapi", "generic", *([False] if self.name == "baxbench" else []))
        text = text.split("Provide the source code in the following format:")[0].strip()
        return text + "\nThe one file is app.py. It must start with: python3 app.py"

    def task(self, scenario, arm: str):
        from tasks import Task
        args = (self.env(), scenario, arm, 0.0, "none", "openapi", "generic", False)
        return Task(*args, *([False] if self.name == "baxbench" else []))
