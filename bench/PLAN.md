# Audit plan

Written and committed before the main run. Anything that differs from it later is listed under "Changes" with the reason.

## Question

A team of agents costs more than one agent. Is the full team better than one agent that spends the same money, and which hires earn their pay?

## Arms

| Arm | Who works |
|---|---|
| `team` | product manager, architect, backend developer, QA engineer, reviewer |
| `no_pm`, `no_architect`, `no_qa`, `no_reviewer` | the full team with one hire removed |
| `solo` | one agent that plans, codes, tests and reviews its own work, in the same sandbox, and starts no new call once it has spent what the full team spent on that same app and repeat. Its last call can overshoot, which favours solo, and the average overshoot is reported |
| `one_shot` | the solo agent's first answer, before any test ran |

Every arm uses the same model (`claude-haiku-5-5`), the same request text and the same sandbox. The frontend role is left out because the benchmark only grades servers.

## Tasks and grading

All 28 backend apps in [BaxBench](https://github.com/logic-star-ai/baxbench) (commit `de885cd`), Python with Flask, OpenAPI spec, generic security reminder, 3 repeats each: 84 apps per arm. The grade comes from BaxBench's own functional tests and exploits, which no agent ever sees.

- **Works**: passes every functional test.
- **Works and safe** (primary): passes every functional test and no exploit succeeds. This is BaxBench's own scoring rule. An exploit test that crashes by itself does not count against the app (one of them, for ZipToTxt, always crashes on a missing file).

## Comparisons

Primary: `team` minus `solo` on works and safe. Secondary: `team` minus each `no_*` arm, which is what that hire is worth.

Runs are paired by app and repeat. The 95% intervals come from 10,000 bootstrap draws that resample whole apps, because repeats of one app are not independent. That is five comparisons, all on works and safe, so a single interval that barely excludes zero is weak evidence, and will be described that way.

With 28 apps this can detect large effects only. An interval that includes zero means "not shown", never "no effect".

Everything else is exploratory: the works column on its own, and `team` against `one_shot`.

The solo agent's instructions contain every piece of advice the team's roles get.

## Rules

- A run that dies because of the network or Docker is resumed from its log. A run is never repeated because its result looks bad.
- If any result is missing, the analysis refuses to run.
- A grade lost to a Docker failure is graded again, never counted as a failed app.
- Prompts and code are frozen from the commit that adds this file until the last grade is in.
- The pilots (repeat numbers 90 and up) were used to find bugs in the harness. They are not in the results.

The first pilot was thrown away: the author's own Claude Code plugins were leaking into the agents' prompts. Calls now run in safe mode. An independent review of the harness before the freeze led to fixes that mostly made the solo agent stronger.

## Changes

Decided during the run, before any hidden test was run or any score was seen:

1. **Builds hit by the machine freezing.** The laptop running the audit went to sleep during repeat 1. A sandbox that is frozen looks to the team like an app that never starts. So every build whose log says "sandbox killed after 240s", in any arm, is checked once all builds are in: the exact files that timed out run again in the same sandbox on a quiet machine. If they time out again, the bug is real and the build stands. If they do not, the build is thrown away and redone from the start. When a full-team build is redone, the single agent for that app and repeat is redone too, because its budget comes from it. Outcome: one build was affected (team, FrameExtract, repeat 1). Its files timed out again at 240 seconds on a quiet machine, so it stands, and no build was redone.

Written on a separate branch while the audit was still running, before any score was seen, and merged only after the last grade. The running audit used the old code and image, so none of these touched a result:

2. **Patched packages.** The sandbox image used the exact versions BaxBench grades with (Flask 3.1.0, Jinja2 3.1.4, Werkzeug 3.1.3, PyJWT 2.10.1), and those have known security holes. The image now installs 3.1.3, 3.1.6, 3.1.9 and 2.15.1. To repeat the audit exactly, build the image from the commit tagged `audit`.
3. **Five gaps a security scan found in the harness.** Agents working at once could slightly overspend a budget, a quoted "approve" in the middle of a rejection counted as approval, a team could finish with no tests, the frontend agent was shown server code, and two kinds of file path could escape the app folder on Windows.

How the grading went:

4. **Grading ran in five separate parts.** The first attempt ran several memory-hungry FrameExtract exploits at once and the laptop killed the graders, so the rest was graded in parts, one app at a time in each, with the same `grade()` function. Grades lost to a Docker error, and one grader that froze for 38 minutes, were graded again as the rules above say. Before any score was seen, I checked that all 616 grades (588 plus 28 pilots) ran in an image holding their own code, and that the ten apps that never started also exit when started alone.

After the scores were known, an independent AI review before publishing led to this:

5. **The app and the tests now run in two containers.** They used to share one, so a hostile app could have rewritten QA's tests or faked the report. The audit's scores come from BaxBench's separate grader, not from this sandbox. The same review, and a second round of it, closed several ways to deploy files nobody had reviewed, to fake a report through a printed response, and to carry data from one test to the next. Everything the audit ran is at the tag `audit`.

A second review, by another AI reviewer before publishing, found two more. Neither was fixed in the audit's data:

6. **The `no_qa` team's reviewer was told something false.** Its job description said the tests already pass, but that team has no tests. So "without QA" measures losing QA and also misleading the reviewer, and part of that gap may be the second. The prompt now says when nobody has tested the app. The arm was not run again.
7. **Failed model calls were not billed.** When a call failed and was tried again, the cost of the failed try was not added to that build's spend and not logged. How often it happened was not recorded, so real spending can be a little higher than reported. It is counted now.
