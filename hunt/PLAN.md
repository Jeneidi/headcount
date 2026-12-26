# Bug hunt plan

Written and committed before any service of the real pile is built into a pile, reviewed or judged. Anything that differs later goes under "Changes" with the reason.

## The question

Building one small app does not need a team: the audits in `bench/` say so. Does searching a big pile of code? One job, given word for word the same to both sides: review every service in `services/` against its `REQUEST.md` and report every place where it does something else.

## Sides

All use `claude-opus-5-6` with the 1,000,000 token window, effort `high`, the same task text, the same Python with Flask, their own temp folder, and macOS's sandbox, which shuts the answer key, this repo, old chats and every other run.

| Side | What it is |
|---|---|
| `crew` | The owner's full Claude Code setup (rules, memory, skills, hooks) as lead, with `CREW.md`: two reviewers per batch of 4 services who do not know of each other, then an auditor who tries to refute every claim on the running service. Servers that send mail, post or spend money are off. |
| `plain`, one run | A bare agent. Its only instruction besides the task is "You are a helpful assistant." No rules, memory, skills, plugins, hooks or MCP servers. Four tools: shell, read, edit, write. No tool that starts or messages an agent. The owner's home folder is shut and the installed AI programs are blocked. The one thing that cannot be removed is a line with the account's email. |
| `plain`, same money | Whole `plain` runs, repeated until they have cost at least what `crew` cost, with everything they found put together. |
| `briefed` | One `plain` run that also gets the team's checklist (`CHECKLIST.md`). It shows how much of a gap is the advice and not the team. |

`crew` differs from `plain` in several things at once: many agents, the checklist, the owner's setup, and Claude Code's own instructions and full tool set. The write-up will not credit any one of them alone.

## The pile

120 services from the third audit in `bench/` (40 kinds of app, 3 different builds of each where there are as many). All of them passed that benchmark's functional tests and withstood its exploits. In 24 of them one ordinary bug is planted by `plant.py` and proven by a test in the sandbox. The other 96 are as an AI wrote them. The whole contest is run twice on this pile.

```
python hunt/plant.py BASE --suite fresh --count 120 --bad 24 --seed 101
python hunt/final.py BASE --reps 1 2
python hunt/referee.py BASE
python hunt/report.py BASE
```

## Scores

- **Real bugs nobody planted.** Every claim outside a planted spot goes to `referee.py`. A blind judge first groups the claims on one service that describe the same mistake, and those count once. Then one wording, picked at random, is judged, and one other if the first is turned down. The judge must quote the request and write a test that fails twice in the sandbox, and a second judge must call the test fair. This is done twice, with a third round if the two disagree. A test that passes once the planted bug is taken out has only found that one, and counts for nobody.
- **Ordinary or freak.** Each real bug is then sorted, blind and by two of three: could somebody who uses the service honestly run into it, or does it take input such as broken Unicode or thousands of nested brackets? **Only ordinary bugs count for the primary score.** This was added because about a dozen of the team's 34 bugs in the last practice round were of the freak kind. Both numbers are published.
- **Planted bugs found**, of 24.
- **False claims**: claims the referee turned down.
- **Cost and time.** A run that breaks down by itself counts with whatever it had written, and is reported as died. A run cut off by a usage limit or an outage starts over from a clean copy. A findings file that is no valid JSON list counts as empty.

The judges are the same model as both sides. They cannot favour a side they do not see, but they may share its blind spots. The judging was changed after an outside review and before the real pile. How many bugs nobody found is not known, so there is no "share of all bugs".

## Comparisons

Primary: ordinary real bugs nobody planted, `crew` minus `plain` same money, averaged over the two runs. The interval comes from 10,000 bootstrap draws that resample whole kinds of app, because builds of one kind share their mistakes. It says how far the result depends on the choice of apps. With two runs per side it says little about luck between runs, so both runs are shown. Secondary: the same against `plain` one run and against `briefed`, and all three with freak bugs included. Everything else is exploratory.

## What decides

- The team is said to beat one agent at the same money only if the primary interval is above zero.
- If it is not, but the interval against one run is, the write-up says that the team finds more than one run, and that no gain beyond the money could be shown.
- If the interval of `crew` minus `briefed` includes zero, or `briefed` closes at least half of the gap between `plain` one run and `crew`, the write-up says that the checklist does much of the work.
- False claims are shown next to every score.
- Every result is published, whichever way it goes, next to the audits in which the team did not win.

## What practice showed

Tuned on apps of the first two audits. These scores count for nothing.

| Practice | crew | plain, one run | plain, same money |
|---|---|---|---|
| 60 services: planted bugs, of 20 | 20 | 20, 20, 20, 20 | 20 |
| 60 services: real bugs nobody planted | 10 | 3, 6, 4, 3 | 6 |
| 6 services (dry run): real bugs nobody planted | 4 | 2 | 4 |
| 240 services: planted bugs, of 80 | 80 | 80 | not run |
| 240 services: real bugs nobody planted | 33 | 3 | not run |

Then the lead of the team was forbidden to drop what its auditors had confirmed, the lock was fixed and the referee repaired. One more round, on 60 other services with 6 planted bugs, all of which every side found:

| Last practice round | crew | plain, one run | plain, same money (7 runs) | briefed |
|---|---|---|---|---|
| Ordinary real bugs nobody planted | 21 | 3 | 5 | 4 |
| Freak ones included | 34 | 3 | 5 | 4 |
| Claims turned down | 6 | 0 | 0 | 0 |
| Cost at list prices | $28.26 | $4.40 | $29.39 | $5.15 |

`crew` minus `plain` at the same money: 16 ordinary bugs, interval 7 to 26. Judging all 40 claims a second time changed no verdict.

The final setup was then tried live on the 6 services of the dry run: 3 ordinary bugs for `crew`, 3 for `plain` at the same money, 3 for `briefed`. So on a handful of services the team has no edge, and none is claimed there.

- With the standard 200,000 token window, `plain` ran out of room on 240 services and handed in nothing. The large window fixed that, so both sides have it here.
- On the 240 services `plain` could not open databases, because of a fault in the lock that is fixed since. `crew` ran before that lock and did not have the problem. The 33 to 3 is therefore too kind to the team. The 60 and 240 rows were also judged before claims were grouped by mistake.
- An earlier version hunted security holes. Its answer key was thrown out, because a review found that most of the benchmark's exploits it rested on do not show a real hole. That also touches the "safe" scores of the audits in `bench/`.
- Planting security holes was dropped when the model's safety filter refused it. The bugs here are ordinary ones.

## Changes

1. **The team's second run handed in nothing, and it counts as nothing.** The program that runs both sides stops all background work 10 minutes after the lead has ended its turn. In the second round the lead started its helpers and ended its turn to wait for them, as it had been told. The timer then killed the helpers in the middle of the search, $34 in. Nobody had noticed this setting. The rule above says a run that breaks down by itself counts with whatever it had written, so **the official result is rounds 1 and 2 with an empty list for the team in round 2.**
2. **One extra round, after the official two.** `run.py` now switches that timer off, for both sides (`CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS=0`, tried on a small job first: with a short timer the job is killed, without one it finishes). Every side then runs once more on the same 120 services, in its own folder, with the same referee. Nothing else changes. This was decided when only the length of each list was known (135 for the team in round 1, 30 to 49 per run for the others) and no claim had been judged. The extra round is published whatever it shows, always labelled as extra, and does not decide the question above.
