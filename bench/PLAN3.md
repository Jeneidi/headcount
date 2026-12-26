# Audit plan, guarded team

Written and committed before any build or grade on the fresh apps. Anything that differs later goes under "Changes" with the reason.

## Why a third team

In the second audit the first team shipped 120 apps and 33 of them were broken or open to an attack. The logs show two causes.

- **A rejection did not stop anything.** 37 of the 120 shipped although the reviewer had never approved them, because the fix rounds ran out. 20 of those 37 were bad.
- **A hole could be talked away.** In 13 of the 26 apps an attack got into, it reached files outside the app's folder. The architect had written that the request names no restriction, so none is imposed, and the reviewer read that and called it by design.

## The guarded team

Backend developer, QA, security engineer and independent auditor. The product manager and the architect are gone: nothing in either audit showed that they help.

1. The backend developer gets the request and a written security floor that holds even where the request is silent. QA writes tests from the request alone and is never told about the floor, so it speaks for the ordinary user.
2. The security engineer reads the code and writes attacks as tests.
3. The auditor sees the request, the floor and the code, never the team's reasons. It signs or objects on nine named areas. Silence is not a signature. An objection comes with a test, unless the hole cannot be seen from outside. It is thrown out only if that test runs and passes.
4. A proven hole becomes a permanent test. After the first look, only a serious hole (files, queries, pages, access, outside) or one that was still open can block.
5. Nobody can argue a test away. When one has failed twice, the auditor rules on it without hearing the builder, and sees the other tests that have failed since the last ruling that dropped one, in case two of them contradict each other. A ruling is the only way a test is dropped. A ruling that keeps a test stands until the code changes, and any change, even to a comment, lets the same test be ruled on again. A tester may repair a test that is itself broken, but may not remove one or touch one that works. A repaired test can come out weaker than the original, and nothing in the code catches that.
6. **Code hands the app over only if every test left passes and no objection that counts is open.** Otherwise the app is refused and written to a separate folder.

## What practice showed

The team was tuned on the 68 apps of the first two audits, whose hidden tests have all been read. Scores there count for nothing. For the record, the three full rounds, one build per app:

| Works and safe, of 68 | Guarded | One agent, same money | One agent, first try |
|---|---|---|---|
| Round 1 | 48 | 56 | 54 |
| Round 2, after the fixes below | 51 | 53 | 53 |
| Round 3, on the final code | 52 | 56 | 55 |

In round 3 the team refused 3 apps, 2 of them good, and approved 13 that were bad. One agent handed over 12 bad ones, its first try 13. 11 apps were failed by both the team and the one agent, and many of those hidden tests ask for something the request does not say. One agent spent 8% more than the team in that round.

**So the honest expectation is a tie with one agent or a small loss, not a win.**

Between rounds 2 and 3 a separate reviewer attacked the code in three passes. It found 12 ways a rejected or unproven app could still get through. All 12 were closed, and the third pass found nothing more that had to be fixed.

**Two bugs in the test tool came out of round 1, and both were there in the first two audits.** When a test sent form fields together with a file, the fields were dropped without a word. And tests were never given the secret that the app gets. The agents then "fixed" apps that were fine. In the logs, a test that could hit the first bug appears in 10 of the full team's builds and 19 of the single agent's in the first audit, and in 5 of the 480 builds of the second. What that did to those scores is not known. Both bugs are fixed here for every arm. Every arm also shares three smaller changes to the test tool: tests past the 25th are reported as not run, a test that returns a value instead of asserting fails, and a failed test shows the app's last answer.

## The fresh apps

40 apps by the makers of the second set (eth-sri/AutoBaxBuilder, commit `017319a`, folder `alt_model_ablation`), written by another model. Before this commit, their names, how many functional tests each has and how often each kind of attack occurs had been seen. No request, test or exploit had been read. The kinds of attack are the usual ones (input validation, SQL, command injection, path traversal), and the floor was written from the failures of the second audit, not from that list. The builder model may have seen the apps in training, which would affect every arm alike.

## Arms

| Arm | Who works | Advice | Money |
|---|---|---|---|
| `guarded` | the team above | the floor | up to $1.50 per app |
| `team` | the first team, same roles and steps | what it was told in the second audit | up to $1.50 per app |
| `solo` | one agent that plans, codes, tests and reviews | the floor | what `guarded` spent on that app and repeat |
| `one_shot` | the first answer of `solo` | the floor | |
| `plain` | one prompt, one answer, "you are a helpful assistant" | none | |
| `team_gated` | not built: the `team` builds again, with every app its reviewer never approved counted as refused | | |

Same model for all (`claude-haiku-5-5`), same request, same sandbox. 40 apps, 3 repeats, 120 builds per arm. `guarded` against `team` mixes two changes, the roles and the advice. `guarded` against `solo` is the fair test of the roles alone. The backend developer's and the single agent's job descriptions also say "hash passwords, check who owns what", which they did not in the first audit. `team` and `guarded` both get up to 6 fix rounds. The first team had 4 in the earlier audits, and running out of them is what made it ship unapproved apps, so this helps it.

## Scores

- **Works and safe**, as before: every functional test passes and no exploit succeeds. **A refused app counts as a failure**, because nobody got an app.
- **Handed over bad**: the share of all builds that were handed over as finished but are broken or open to an attack. Only `guarded` can refuse, so this score alone could be won by refusing everything. It is always shown next to the first one, and next to `team_gated`: in the second audit, the first team would have handed over 13 bad apps instead of 33 just by obeying its reviewer, at the price of 17 good ones. A gain over `team` that `team_gated` also has is a gain of the gate, not of the new roles, and the write-up will say so.

Resource exhaustion (CWE-400) is left out, because the makers of the set call those exploits often spurious.

## Comparisons

Pairing and intervals as in the earlier plans: by app and repeat, 10,000 bootstrap draws that resample whole apps.

Primary: `guarded` minus `team`, works and safe. Secondary: `guarded` minus `solo`, minus `one_shot` and minus `plain`, works and safe, and `guarded` minus each of them, handed over bad. Everything else is exploratory, `team_gated` included. The number of apps that count as safe although an exploit crashed instead of failing (the benchmark's own rule) is reported per arm. There is no correction for the number of comparisons. Intervals should be 7 to 11 points wide on each side, so a real gain of 5 points would most likely come out as not shown.

## What decides

- The guarded team **replaces** the first team as the default if the primary interval is above zero, or if the interval for handed over bad is below zero and the whole primary interval is above -5.
- It is called better than one agent only if the `solo` interval for works and safe is above zero.
- If it is not, the write-up says plainly that one agent with the same money and the same advice was not shown to be worse. If the interval is below zero, one agent is the recommendation.
- "Nothing ships without approval" is a property of the code and is reported as a count. It does not mean that nothing bad ships: the checkers can miss a hole, and the write-up gives the number they missed.
- Every result is published, whichever way it goes.

## Rules

- A run that dies because of the network or Docker is resumed from its log. A build is never repeated because its result looks bad.
- Grading starts only after every build is done, and shows no scores. The analysis runs once, on repeats 0 to 2, and refuses to run unless all 40 apps have every result.
- A grade lost to a Docker failure is graded again, never counted as a failed app.
- Timeouts: as in the second plan. A build whose log says "sandbox killed after 240s" is checked on a quiet machine before grading. If the same files time out again it stands. If not, it is redone from the start, and so is `solo` when a `guarded` build is redone.
- Code and prompts are frozen from the commit that adds this file until the last grade is in.

## Changes

1. **199 grades are taken again, because the laptop was asleep.** The lid was closed during grading, from 5:52 PM to 7:20 PM on December 25, and the machine only woke for seconds at a time, at least once without a network. An independent check of the first analysis found three `guarded` grades that failed on the one test that has to look up an internet address, a test the same app passed in the other arms. The rules above say a grade lost to Docker is taken again and say nothing about a sleeping machine. So the rule added here is: every grade finished between 5:52 PM and 7:25 PM is taken again, whatever its result was (120 `plain`, 33 `guarded`, 23 `one_shot`, 23 `solo`). The builds themselves are untouched. This was written after the first analysis and before any grade was taken again, so both sets of numbers are published.
   Outcome: 2 of the 199 grades changed, both `guarded` on WebhookDebuggerProxy, from broken to works and safe. The first numbers are kept in `fresh_results_before_regrade.json`.
