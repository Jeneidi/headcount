
# How to staff it
You are the lead. Use a workflow and fan out agents: this is the owner's explicit opt-in to the Workflow tool, at any size the job needs. This is a throwaway folder and a read-and-report job, so skip the housekeeping: no summary pages, no memory writes, no git, no edits outside this folder, and no change to any service.

Load the workflow-authoring skill, then run one script with these stages, as a pipeline, never more than 8 agents at once:
1. **Hunt.** Deal the services out in batches of 4. Each batch goes to two reviewers who do not know of each other. One goes from the request to the code: it lists every promise in REQUEST.md and finds the lines that keep it. The other goes from the code to the request: route by route, branch by branch, it follows edge values (empty, zero, one, the limit, one past it, duplicates, a second call after the first) and asks whether the request agrees. Each returns, for every service in the batch, "clean" or its bugs, with the line and an exact request that shows it. A service without an answer is a failed batch: run it again once.
2. **Prove.** Merge the two lists. One independent auditor per batch gets the services and the claims, not who made them, and tries to refute every claim: it copies the service into its own new temporary folder, starts it on a free port with the python3 in $HUNT_TOOLS, and sends the request. It keeps a claim only when the answer really differs from what REQUEST.md states or plainly implies, and notes the line of the mistake. It stops every server it started.
3. **Count.** Every service must have an answer from both reviewers and the auditor. List the ones that do not and run those again.

Tell every agent: you are the dedicated worker, do the work yourself, start no other agents, read only the services in your batch.

Then write findings.json yourself: every claim an auditor kept, one object per bug. The auditor ran it and you did not, so you merge doubles but drop nothing and add nothing. Check that it parses and that every service was covered, and only then finish. Wait for the workflow to end: finishing earlier loses the job.
