# Audit plan, second team

Written and committed before any build or grade on the unseen apps. Anything that differs later goes under "Changes" with the reason.

## Why a second team

The first audit could not show that the full team beats one agent with the same money. Its logs show where the money went:

- 34% of the team's spend went to fix rounds. Of 152 re-checks, 28 improved the team's own score and 38 left exactly the same tests failing.
- The reviewer rejected 82 times and approved 60 times.
- Many failed apps failed because an agent invented a rule, such as a minimum password length the request never states.

Published work points the same way: most failures of model-written tests are false alarms (arXiv 2612.33596), and at equal cost 1 of 66 techniques beat drafting several times and keeping the best (arXiv 2610.38977).

## The second team

Money is spent only where there is proof of a problem.

1. Two developers build the app apart, one defensive, one literal. QA writes tests from the request alone.
2. Every test must quote the request. Code checks the quote, and a test without a real one is deleted.
3. Both apps sit the same tests and the same open questions. Where they agree, nobody spends anything. A question whose answer changes when it is asked twice is dropped.
4. Where they differ, the architect rules on that point only. The app with fewer faults goes on.
5. The reviewer must back an objection with an attack that works, or point to the line for a hole that cannot be seen from outside.
6. After testing, a patch is kept only if it leaves fewer faults, and the first one that does not help ends that step. After review, a patch is kept if it closes at least one attack that worked and adds no fault. A fix for a hole that cannot be tested from outside is kept without proof that it helped, as long as nothing else gets worse.

## Why new apps

This team was designed after reading the hidden test failures of the 28 BaxBench apps, and practised on them. Scoring it there would be cheating. In that practice, one repeat, it scored 17 of 28 works and safe. That number is flattering and is not used for anything. It is judged on the 40 new apps of AutoBaxBench (eth-sri/AutoBaxBuilder, commit `017319a`, the version without resource-exhaustion exploits, which its authors exclude as often spurious): 10 easy, 20 medium, 10 hard. Nobody involved had opened their specifications, tests or exploits when this was committed. Only file names and the shared harness code had been read. Two of the 40 have no exploit tests in this version, so for them works and safe means works. The model may have seen them in training, which would affect every arm alike.

## Arms

| Arm | Who works | Money |
|---|---|---|
| `proof` | the second team | up to $1.50 per app |
| `team` | the first team, same roles and steps, with the changes listed below | up to $1.50 per app |
| `solo` | one agent that plans, codes, tests and reviews | what `proof` spent on that app and repeat |
| `best_of` | one QA test file (one chance to repair it), then draft after draft, best score ships | what `proof` spent on that app and repeat |
| `one_shot` | the solo agent's first answer | |

Same model for all (`claude-haiku-5-5`), same request, same sandbox. 40 apps, 3 repeats, 120 builds per arm. A matched arm starts no new call once its money is gone. Its last call can overshoot, which favours it, and the average overshoot is reported for both.

**The other arms are not the ones from the first audit.** Reading the failures taught two lessons that are advice, not teamwork: never invent a rule, and never refuse to start because of a secret in the environment. To keep them from deciding the result, every arm gets them. In `team`, all roles read them with the request. In `proof` they go to one developer, and the other, who builds defensively, gets only the second. The sandbox also changed since the tag `audit`: two containers, patched packages, stricter budget and verdict rules, and a repair turn for a test file that ran no tests. So scores must not be compared between the two audits.

## Comparisons

The score is **works and safe**: every functional test passes and no exploit succeeds, graded by the benchmark's own tests, which no agent sees. Pairing and intervals are as in the first plan: by app and repeat, 10,000 bootstrap draws that resample whole apps.

Primary: `proof` minus `team`. Secondary: `proof` minus `solo`, and `proof` minus `best_of`. Everything else is exploratory, including results by difficulty.

**How small a gain this can show.** With 28 apps the intervals were about 8 points wide on each side. With 40 they should be near 7. A real gain of 3 or 4 points would most likely come out as not shown.

## What decides

- The second team **replaces** the first if the primary interval is above zero, or if the whole interval is above -5 points and it costs less with an interval that excludes zero.
- It is called **better** only if the primary interval is above zero, and better than a single agent only if the `solo` interval is above zero.
- If the `best_of` interval is not above zero, the write-up says that plainly: at the same price, drafting again and again was not shown to be worse than this team. If it is below zero, drafting is the recommendation.
- Otherwise the first team stays, and this result is published all the same.

## Rules

- A run that dies because of the network or Docker is resumed from its log. A build is never repeated because its result looks bad.
- Grading starts only after every build is done, and shows no scores. The analysis runs once, on repeats 0 to 2, and refuses to run unless all 40 apps have every result.
- A grade lost to a Docker failure is graded again, never counted as a failed app.
- **Timeouts.** Once all builds are in and before grading, every build in any arm whose log says "sandbox killed after 240s" is checked: the files that timed out run again in the same sandbox on a quiet machine. If they time out again, the build stands. If not, it is thrown away and redone from the start. When a `proof` build is redone, `solo` and `best_of` for that app and repeat are redone too, because their budget comes from it.
- Code and prompts are frozen from the commit that adds this file until the last grade is in.

An independent review of the code and this plan before the freeze found 14 problems worth fixing. All were fixed first, including one that let an app that does not start beat one that runs, and one that gave the new advice to every arm but `team`.

## Changes

During the builds, before any grade was run:

1. **The builds were stopped and started again twice.** The laptop was overloaded by other work in the first repeat, and later ran on battery for a moment. Every build carried on from its log, as the rules above allow. From the first restart, a small script outside this repository ran the builds only while the laptop was plugged in and not overloaded.
2. **Twelve builds were redone under the timeout rule.** Their logs said "sandbox killed after 240s": five `solo`, five `best_of` and two `team`, all in repeat 0. On a quiet machine the same files finished in 2 to 5 seconds, so all twelve were thrown away and redone from the start. No `proof` build was affected, so no budget changed. No build in the final data has a timeout.

After the scores were known:

3. **A known gap in the bills.** As in the first audit, a model call that failed and was tried again was not added to the spend. That was fixed on `main` while this audit ran on its frozen code, so real spending can be a little higher than reported in every arm.

## Outcome

The analysis ran once. `proof` minus `team`: 0.0 points, 95% interval -11.7 to +11.7. The second team cost less, but the interval reaches below -5, so by the rule above **the first team stays**. `proof` minus `solo`: -7.5 (-16.7 to 0.0). `proof` minus `best_of`: -1.7 (-12.5 to +9.2). So at the same price, drafting again and again was not shown to be worse than this team, and neither was one agent working alone.
