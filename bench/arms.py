"""The payroll audit: which team shapes are compared, and on what."""
from headcount.team import FULL_TEAM

ARMS = {"team": FULL_TEAM,
        **{f"no_{gone}": tuple(r for r in FULL_TEAM if r != gone) for gone in ("pm", "architect", "qa", "reviewer")},
        "solo": ("solo",)}  # starts no new call once it has spent what the full team spent on the same task and repeat
MODEL = "claude-haiku-5-5"
CAP = 1.50  # US dollars a team may spend on one app before it must ship what it has
