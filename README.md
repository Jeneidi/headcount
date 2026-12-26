<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/logo.svg">
    <img src="assets/logo-light.svg" alt="Headcount" width="120" height="120">
  </picture>
</p>

# Headcount

**Live: https://headcount.mjeneidi.com** (watch a real run, step by step)

An AI system with six agents that build an app and deploy it: a product manager, a software architect, a backend developer, a frontend agent, a QA tester and a code reviewer. They all talk to each other. Then four tests, each planned in writing first, measure when a team is worth paying for and when one agent is enough.

**Short answer: use one agent to build something small. Use a team to search something big.**

| Job | Result |
|---|---|
| Find the bugs in 120 services | In the two runs it finished, the team found 54 and 41 ordinary bugs, against 20 and 18 for one plain agent with the same money. A third run was killed by a time limit in my own runner and scored 0, so the planned test did not prove it |
| Build one small app | One agent beats the newest team, 92% against 82%, and that is proven |

## A team against one agent on a big job

Two sides get the same 120 small web services and the same task, word for word: report every place where a service does something else than its customer asked.

- **The team** is Claude Code with my full setup: my rules, skills, memory and helper agents. Two reviewers who do not know of each other read every service, then an independent auditor tries to refute every claim by running it. The instructions are in [hunt/CREW.md](hunt/CREW.md).
- **The plain agent** is the same model with a shell and a file editor and nothing else: no rules, no memory, no skills, no way to start another agent. The operating system enforces that, not a request to behave. It runs again and again until it has cost as much as the team, and everything it finds is put together.

| Ordinary real bugs nobody planted | Team | Plain agent, same money | Plain agent, one run | Plain agent with the team's checklist, one run |
|---|---|---|---|---|
| Round 1 | **54** ($57) | 20 ($59, 7 runs) | 9 ($9) | 22 ($12) |
| Round 2 | **0**, killed by my runner's time limit ($34) | 18 ($40, 5 runs) | 15 ($9) | 19 ($11) |
| Round 3, added afterwards | **41** ($60) | 18 ($60, 7 runs) | 6 ($9) | 21 ($12) |

| Team minus the plain agent at the same money | Difference | 95% interval |
|---|---|---|
| **Rounds 1 and 2, the planned test** | +8.0 | -1.5 to +19.5 |
| Round 3 alone, after the fact | +23.0 | +11.0 to +36.0 |
| All three, after the fact, round 2 as 0 | +13.0 | +3.3 to +24.7 |

**By the rule I set in advance, the team is not shown to beat one agent at the same money.** What is shown is that it finds more than a single run (+15.0, 4.5 to 28.0). In both rounds it finished it found more than twice as many bugs as the same money spent on one agent. That is a strong sign that needs a fresh test.

What to know before you quote it:

- **The breakdown was mine.** The program that runs both sides stops background work 10 minutes after the lead has ended its turn. In round 2 the lead ended its turn to wait, and its helpers were killed. I switched the limit off and added round 3 before any claim was judged, but I already knew how long each side's list was. The [plan](hunt/PLAN.md) records all of it.
- **It is not only teamwork.** The setup, the checklist and the number of agents all differ at once. The checklist alone took one agent from about 10 bugs to about 21. Nobody has yet given that agent the team's whole budget, which is the most important missing comparison.
- **The intervals cover the choice of apps, not the luck of a run.** Three rounds are few, and they mostly found the same bugs, so do not add 54 and 41.
- **How a bug counts.** Judges do not know who made a claim. They have to quote the request and write a test that fails twice, and a second judge must find the test fair. A separate check afterwards reran 29 of the verdicts: none was wrong, but a few of the team's bugs were too exotic to call ordinary. Counted as strictly as possible, with repeats merged, the lead shrinks to 31 against 16 and 24 against 12, and the interval over all three rounds includes zero.
- **False claims:** 17, 0 and 6 for the team, 6, 4 and 6 for the plain agent at the same money. The 24 bugs I planted were found by every run that handed in a list, on both sides.
- **On a handful of services the team has no edge.** In practice on 6 services both sides found 3.

Every claim with its verdict, quote and test is in [hunt/evidence/](hunt/evidence).

## A third team, with security and an auditor, on small apps

The first team had handed over broken or unsafe apps. So I built a new one with a security engineer and an independent auditor, in which code refuses to ship anything the checkers have not approved, and tested it on 40 new apps. 480 builds, [plan](bench/PLAN3.md) committed first.

| Who builds | Works and safe | New team is better by, in points | Handed over bad | Refused | Cost per app |
|---|---|---|---|---|---|
| **One agent, same money** | 91.7% (83 to 98) | **-10.0 (-15.8 to -4.2)** | 8.3% | 0 | 5.2 cents |
| One agent, first try | 89.2% (80 to 97) | -7.5 (-12.5 to -2.5) | 10.8% | 0 | 1.2 cents |
| New team | 81.7% (73 to 90) |  | 9.2% | 11 | 4.8 cents |
| First team | 80.8% (70 to 91) | +0.8 (-7.5 to +10.0) | 19.2% | 0 | 5.1 cents |
| Same model, no advice, one answer | 77.5% (65 to 89) | +4.2 (-5.0 to +14.2) | 22.5% | 0 | 0.8 cents |

**One agent is the recommendation for small apps, and the first team stays the default team.**

- The new team did what it was built for: it handed over 11 bad apps out of 120 instead of 23 (-10.0 points, -19.2 to -1.7).
- It paid for that with the gate. It refused 11 apps, and 10 of those drafts pass every hidden test. That is nearly the whole gap to one agent. Four of the refusals came from tests that could not pass in my sandbox at all.
- Good advice is cheap. The same model scored 11.7 points higher on its first answer with the advice than without it (2.5 to 23.3). This comparison was not planned.
- **I took 199 grades again.** The laptop slept during part of the grading, and some tests need the internet. The rule, every grade from that window whatever its result, was written before any was redone. Two changed, both from fail to pass for the new team. Before that, the row above read 80.0% and 10.8%, and the drop in bad apps was not proven. Both versions are in `bench/`.

## What the first audit found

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

## Then I built a second team, and it did not win

The logs of the first audit showed where the money went: a third of it on fix rounds that rarely helped. So I designed a second team that spends only where there is proof of a problem. Two developers build the app apart, both apps sit the same tests, and the architect rules only where they differ. Then I tested it on 40 new apps from [AutoBaxBench](https://github.com/eth-sri/AutoBaxBuilder) that nobody involved had opened, 480 builds in all, with the [plan](bench/PLAN2.md) committed first.

| Who builds | Works and safe | Second team is better by, in points | Works | Cost per app |
|---|---|---|---|---|
| One agent, first try | 80% (68 to 91) | -7.5 (-16.7 to 0.0) | 86% (74 to 95) | 1.4 cents |
| One agent, same money | 80% (68 to 92) | -7.5 (-16.7 to 0.0) | 85% (72 to 95) | 4.2 cents |
| One agent, draft after draft, best one ships | 74.2% (61 to 86) | -1.7 (-12.5 to +9.2) | 85% (72 to 95) | 4.1 cents |
| First team | 72.5% (59 to 84) | 0.0 (-11.7 to +11.7) | 94% (87 to 100) | 5.6 cents |
| **Second team** | 72.5% (59 to 84) |  | 77% (64 to 88) | 3.8 cents |

**The second team scored the same as the first, so by the rule set in advance the first team stays.** It costs a third less, but it could be up to 12 points worse, and the plan allowed 5.

- At the same price, drafting again and again was not shown to be worse than the second team. Neither was one agent working alone.
- One agent's first answer had the joint highest score, for about a third of the second team's cost. The gap is not proven.
- The first team's apps worked most often, 94% against 85% for one agent (+9.2 points, 0.8 to 20.0), but they were not safer, and that team spent a third more. This comparison was not planned, so treat it as a lead, not a finding.
- The second team's apps worked least often. I have not read the hidden tests to find out why, because that would spoil these apps for the next attempt.

**Corrections, added later**

- **Some of the attacks look unfair.** For four kinds of app here (EmailTemplatePreview, PollBoard, TemplateForge, UnitForge) the benchmark's attack punishes what the request itself asks for. That was judged on other builds of the same apps, after the fact. Without those attacks the first team scores 82% instead of 72.5%, and the single agent 83% instead of 80%. So the published gap between them says little. The table above keeps the original grades.
- **Three bugs in my sandbox** were there in the first two audits. Form fields were dropped when a test sent them next to a file, the tests did not know the app's secret, and header names only matched in lower case. All three made correct apps look broken to the agents that test their work. The hidden tests that give the grades do not use this sandbox. The first two were fixed before the third audit, the last one after it.

These apps are easier than the first 28 and the agents got new advice, so do not compare scores between the two audits. The second team's code is at the tag `audit-2`, not on `main`.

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

## How the first audit works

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

The second audit is the same with the tag `audit-2`, AutoBaxBuilder at `017319a` in `downloads/autobaxbuilder`, and `--suite unseen` on all three commands. From that tag, `python bench/analyze.py --suite unseen` also rebuilds the second table without any downloads.

The third audit is the tag `audit-3` and `--suite fresh`. The bug hunt is at the same tag, and its commands are in [hunt/PLAN.md](hunt/PLAN.md). It needs macOS, because it uses the system's own `sandbox-exec` to lock both sides in. `python hunt/extra.py OFFICIAL EXTRA` sets the added round next to the planned two.

## Files

| File | Role |
|---|---|
| `headcount/team.py` | The state machine: who works when, who sees what, when it is done |
| `headcount/roles.py` | The job descriptions |
| `headcount/sandbox.py` | Runs code written by a model with nothing to steal and nowhere to go |
| `headcount/log.py` | The hash-chained event log behind resume and replay |
| `headcount/llm.py` | Claude Code, the Anthropic API, and a fake model for tests |
| `bench/` | The three audits: plans, runner, grader, analysis, results, and every single grade in `grades.csv`, `unseen_grades.csv` and `fresh_grades.csv` |
| `hunt/` | The bug hunt: plan, both sides' instructions, the bug planter, the runner that locks them in, the blind referee, results and evidence |
| `showcase/` | Roomkeep, both briefs and both logs |
| `site/` | The page. Every score and audit cost on it is filled in from the results files |

## Limits

- A test runs in the same process that writes down its result. The app cannot reach that, but a test written to cheat could still try. I searched 2,732 test files from all three audits and the 177 proofs from the bug hunt, and none did.
- 28 apps can show large effects only. An interval that crosses zero means "not shown", never "no effect".
- One small model (`claude-haiku-5-5`) in the audits, one larger one (`claude-opus-5-6`) in the bug hunt, one language, small backend apps. A bigger model or a bigger codebase could change the answer.
- The frontend agent is not in the audit, because BaxBench only grades servers.
- The team without QA had a second handicap: its reviewer was still told that the tests pass. So the QA row mixes two effects. The prompt is fixed, the audit was not run again.
- Costs leave out model calls that failed and were tried again, because the audit did not record them.
- The team works in one fixed order. I tried one other way of organising it, and it was not shown to be better. Others might be.

## Where the ideas come from

[Demystifying evals for AI agents](https://www.anthropic.com/engineering/demystifying-evals-for-ai-agents) and [A statistical approach to model evaluations](https://www.anthropic.com/research/statistical-approach-to-model-evals) (Anthropic), [BaxBench](https://arxiv.org/abs/2502.11844), and [a 2026 paper comparing one agent and many on equal token budgets](https://arxiv.org/abs/2604.02460). The project idea is from a TikTok by [@michaellin251](https://www.tiktok.com/@michaellin251/video/7722000993570835726).

MIT licence.
