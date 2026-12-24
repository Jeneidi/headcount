<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/logo.svg">
    <img src="assets/logo-light.svg" alt="Headcount" width="120" height="120">
  </picture>
</p>

# Headcount

**Live: https://headcount.mjeneidi.com** (watch a real run, step by step)

An AI system with six agents that build an app and deploy it: a product manager, a software architect, a backend developer, a frontend agent, a QA tester and a code reviewer. They all talk to each other. Then an audit removes four of them, one at a time, to measure what each hire is worth.

## What the audit found

**On equal money, the team was not shown to beat one agent, and no single hire was shown to earn its pay.** I built 504 apps to find out (84 per row; the first-try row reuses the single agent's first answer).

| Who builds | Works and safe | Full team is better by, in points | Works | Cost per app |
|---|---|---|---|---|
| One agent, first try | 50% (32 to 68) | +4.8 (-4.8 to +15.5) | 64% (46 to 81) | 0.9 cents |
| One agent, same money | 51% (33 to 69) | +3.6 (-4.8 to +11.9) | 65% (48 to 82) | 4.7 cents |
| **Full team** | 55% (38 to 71) |  | 65% (50 to 81) | 4.4 cents |
| Team without the product manager | 46% (30 to 63) | +8.3 (-2.4 to +20.2) | 61% (44 to 77) | 3.8 cents |
| Team without the software architect | 56% (39 to 71) | -1.2 (-7.1 to +4.8) | 69% (54 to 83) | 3.5 cents |
| Team without the QA tester | 50% (33 to 67) | +4.8 (-4.8 to +14.3) | 60% (44 to 75) | 3.7 cents |
| Team without the code reviewer | 54% (37 to 70) | +1.2 (-3.6 to +6.0) | 68% (52 to 82) | 2.6 cents |

Brackets are 95% intervals. Every interval in the third column includes zero, so none of these differences is proven. Costs are at API list prices. The third column was planned in advance, except its first-try row. That row and the Works column are exploratory.

The team here is five agents: BaxBench only grades servers, so the frontend agent sat the audit out.

- The team's best guess is a small lead over one agent with the same money. The data fits anything from a bit worse to clearly better.
- The product manager has the largest estimate of any hire, and the architect the smallest. Neither is proven.
- One agent's first answer scored close to the full team for about a fifth of the cost. On small apps like these, that is the baseline a team has to beat.
- The single agent actually spent 8% more than the team, because its last call can go over. That favours the single agent.
- No row passes FrameExtract or ShopOverview. In ShopOverview, 10 of the 21 apps refuse the test's sign-up, whose password is five letters long, and the other 11 refuse the test's product file. FrameExtract looks unfair: it wants an image that matches, byte for byte, one made by my Mac's own ffmpeg. 11 of its 21 apps returned an image that did not match, and the other 10 failed outright. I left it in because the plan did. Checked afterwards: dropping FrameExtract, or accepting those 11 images, leaves every interval including zero.

## How a request becomes an app

```
request -> product manager   tickets with checkable criteria
        -> software architect   the API design everyone builds against
        -> backend + frontend + QA   at the same time, from the same design
        -> sandbox   runs the app and QA's tests
        -> code reviewer   approves, or sends it back with what is broken
        -> deploy   only after an approval
```

- **Models propose, code decides.** Agents have no tools. They return text, and plain Python decides what to write, what to run and when to stop. No agent can mark its own work as done.
- **QA never sees the code.** It writes tests from the request and the design, so it cannot copy the developer's mistakes into the tests. A developer who thinks a test is wrong has to argue it out with QA, quoting the request.
- **Everyone has a lane.** The frontend agent writes only under `static/`, the backend developer only outside it, and nobody but QA can touch the tests. Writes outside a lane are blocked and logged.
- **The sandbox assumes the code is hostile.** The app and the tests get a container each and can only talk over a private loopback, so an app cannot read, change or fake its own tests. No network, no root, no capabilities, a read-only disk, limits on memory, processor, process count and time, and nothing from your machine mounted inside it. Every test gets a fresh server and an empty database.
- **Every run has a budget and a log.** The log is append-only and hash-chained, so changing one line breaks every line after it. That catches careless edits, not a determined forger, because there is no secret key. A run that crashes picks up from its log and never pays twice for a finished step. `headcount replay` plays any run back for free.

## The app they shipped

[Roomkeep](https://roomkeep.mjeneidi.com) gives a renter a dated, sealed photo record of an empty apartment, so nobody can quietly change it later. Six agents (all `claude-opus-5-6`) built it from [one page of requirements](showcase/request.md) in 6 calls for $1.82: 12 of QA's 12 tests passed and the reviewer approved it on the first look. I found its look generic, so the frontend agent and the reviewer redesigned it from [a second brief](showcase/redesign.md) in 4 calls for $2.48. The reviewer rejected the first version of that one, and no automated tests ran on it. The redesign I did not pick cost another $2.55. Prices are API list prices.

What was not the agents: I wrote both briefs, including the art direction, picked the better of two redesigns, fixed one line of CSS alignment by hand, updated Flask to a patched version and put it online. Both logs are in [showcase/](showcase), so you can replay them.

## How the audit works

The [plan](bench/PLAN.md) was committed before the main run, and everything that changed later is listed in it.

- **Hidden tests.** All 28 backend apps in [BaxBench](https://github.com/logic-star-ai/baxbench), graded with its own functional tests and its own security exploits. No agent ever sees either. An app counts only if it passes every test and no exploit works.
- **Equal money.** The single agent gets the same model, the same sandbox, all the advice the team gets, and as much money as the team spent on that same app. Without that, a team can win only because it spent more.
- **One hire removed at a time.** The same apps are built again without the product manager, then without the architect, and so on.
- **Honest error bars.** 3 repeats of each app per team. The 95% intervals resample whole apps, because repeats of one app are not independent.

## Run it

You need Python 3.12, Docker, and either [Claude Code](https://claude.com/claude-code) signed in or an Anthropic API key.

```
pip install -e .
docker build -t headcount-box -f bench/box.Dockerfile bench
headcount build showcase/request.md --out my-app
headcount replay showcase/log.jsonl
```

With an API key: `pip install -e ".[api]"`, set `ANTHROPIC_API_KEY`, and add `--api IN OUT` with your model's list price per million tokens. `--team` picks who works, `--budget` caps the spend, `--base` changes an app that already exists, and `--deploy "command"` runs only after the reviewer approves.

Claude Code adds a short note with your account's email to what the model reads. Check a log for it before you publish one.

```
pip install -e ".[test]" && pytest -q      # the sandbox tests need Docker
```

`python bench/analyze.py` rebuilds the results table from `bench/grades.csv`.

To repeat the whole audit, check out the tag `audit` and build the image from there. Then clone BaxBench at `de885cd` into `downloads/baxbench`, `pip install -e ".[bench]"`, then run `python bench/run.py --reps 0 1 2`, `python bench/grade.py` and `python bench/analyze.py`.

## Files

| File | Role |
|---|---|
| `headcount/team.py` | The state machine: who works when, who sees what, when it is done |
| `headcount/roles.py` | The job descriptions |
| `headcount/sandbox.py` | Runs code written by a model with nothing to steal and nowhere to go |
| `headcount/log.py` | The hash-chained event log behind resume and replay |
| `headcount/llm.py` | Claude Code, the Anthropic API, and a fake model for tests |
| `bench/` | The audit: plan, runner, grader, analysis, results, and every single grade in `grades.csv` |
| `showcase/` | Roomkeep, both briefs and both logs |
| `site/` | The page. Every score and audit cost on it is filled in from `bench/results.json` |

## Limits

- 28 apps can show large effects only. An interval that crosses zero means "not shown", never "no effect".
- One small model (`claude-haiku-5-5`), one language, small backend apps. A bigger model or a bigger codebase could change the answer.
- The frontend agent is not in the audit, because BaxBench only grades servers.
- The team without QA had a second handicap: its reviewer was still told that the tests pass. So the QA row mixes two effects. The prompt is fixed, the audit was not run again.
- Costs leave out model calls that failed and were tried again, because the audit did not record them.
- The team works in one fixed order. Another way of organising the same roles might do better.

## Where the ideas come from

[Demystifying evals for AI agents](https://www.anthropic.com/engineering/demystifying-evals-for-ai-agents) and [A statistical approach to model evaluations](https://www.anthropic.com/research/statistical-approach-to-model-evals) (Anthropic), [BaxBench](https://arxiv.org/abs/2502.11844), and [a 2026 paper comparing one agent and many on equal token budgets](https://arxiv.org/abs/2604.02460). The project idea is from a TikTok by [@michaellin251](https://www.tiktok.com/@michaellin251/video/7722000993570835726).

MIT licence.
