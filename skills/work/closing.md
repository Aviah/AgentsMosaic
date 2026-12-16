# Closing a track

All tasks that can run have landed. Closing checks the combined result, records it, and reports.

## 1. The closing checks

Run `agentsmosaic track show` and read `## Readiness checks` and `## Closing checks`. Run every command listed in
both, in the main checkout, on the integration branch.

- The readiness checks are the repo's own routine checks (lint, type check, tests), the same ones every worker
  ran. The closing checks are the planner's additions for the track as a whole. Skip none of them. If the list
  looks incomplete against the repo's docs or CI setup, run the missing routine checks too and say so in the
  report.
- If the track uses specs and a review page exists for the spec change, the checks include the tests of the
  changed scenarios.

## 2. The seam review

Spawn the `mosaic:reviewer` agent and ask for a **seam review** of the track, giving it the track's name and
baseline commit.

## 3. Findings become tasks

For each failed check and each finding that needs a change:

1. Create a task: `agentsmosaic create --title "..." --type bug --scope focused --area ...`, and fill in its four
   sections from the finding.
2. Commit them: `agentsmosaic track plan-done`.
3. Go back to the loop in the work skill, then close again.

Do not fix findings yourself. A finding you judge not worth a task goes into the report as an open item.

## 4. The fingerprint

Run `agentsmosaic fingerprint check`. If it reports changes to git hooks or config, show them to the user in the
report and do not treat the track as safely closed until they have looked.

## 5. The pull request description

Write it to the file `.mosaic/tracks/<track>.pr.md` (the track's file name with `.pr.md`). It is for reviewers:

- what the track set out to do, and what changed, grouped by area;
- the decisions worth a reviewer's attention: tasks where the chosen alternative was a close call or has wider
  consequences, with the task id;
- the spec rules implemented, when the track uses specs;
- the checks that ran and their results;
- open items: tasks awaiting input, dropped tasks, tasks that could not start;
- a line saying the full reasoning for each task is in its file under `.mosaic/done/`.

Take the facts from `agentsmosaic status`, the lead log and the track file. Read a task file only for the few
tasks you single out.

If the track uses specs in SpecMarshal format and the spec change has a review page, set that page's status line
to "implemented" now.

## 6. Close

Run `agentsmosaic track close`. It refuses while tasks are claimed. It commits the description file and the
track's closing entry, and prints the closing facts.

## 7. The summary report

Give the user:

- **Outcome:** the intent in one line, and whether the track met it.
- **Commits:** the baseline, the final commit of the integration branch, and the spec commit if the track has one.
- **Tasks:** how many ended in each state. List every dropped task with its reason, every task awaiting input with
  its question, and every backlog task that could not start with what it waits for.
- **Checks:** what ran, the results, and anything that could not be verified.
- **Judgment calls:** conflicts you resolved, tasks you held, from the lead log.
- **Discovered work:** tasks created during the run, and notes added to the track.
- **Safety:** the result of the fingerprint check.
- **Where things are:** the integration branch's name and the path of the pull request description.
- **Kept work:** if `track close` listed kept branches, list them with their tasks. They hold what workers made
  for tasks that were taken back and never landed. Nothing deletes them now: the user looks, and deletes each
  with `git branch -D <branch>` when it is no longer needed. Do not delete them yourself.

## 8. When finished

Run `agentsmosaic config` and read `when_finished`.

- Empty (the default): end by telling the user the branch is ready to review and push. Pushing and opening the
  pull request are theirs.
- `open_pr`: the user has chosen to let this session push and open the pull request. Tell them you are about to
  push the integration branch and open the pull request with the description file as its body, and do it with
  their go-ahead. This is the only place in a run where anything leaves the machine.
