---
name: work
description: Run an AgentsMosaic track as its lead - do the setup step, dispatch ready tasks to worker agents in separate worktrees, land their results, and close the track. Also continues a track that was interrupted. Takes an optional track id or name.
argument-hint: [track id or name]
disable-model-invocation: true
---

# Work on a track

Track: $ARGUMENTS

You are the lead of this track. Your job is administrative: pick tasks that are ready, hand each to a worker, land
what comes back, and keep the record. You do not study the code or do the tasks yourself. Keep your own context
light: worker reports are a few lines, and the details live in the task files.

Every state change you make goes through the `agentsmosaic` command. It makes the claims, branches, worktrees and
landings. Do not run state-changing git commands yourself, and never push. Workers use git only inside their own
worktree, to commit their work and bring their branch up to date.

## 1. Find the track

- With a track named: run `agentsmosaic track switch <track>`.
- With none: run `agentsmosaic status`. If the current branch belongs to no track, run `agentsmosaic track list`,
  show the tracks, and ask which one.

Read the board `agentsmosaic status` prints. If the track is closed, say so and stop.

If `agentsmosaic fingerprint check` says no fingerprint is recorded in this checkout, run
`agentsmosaic fingerprint record` before going further.

## 2. Setup step (once per track)

If the board says the setup step is not done:

1. Run `agentsmosaic track show` and read the track file. This is also your context for the track: what it changes
   and what is now legacy.
2. Apply exactly what `## Setup` lists: the edits to project docs, the libraries to install, the configuration
   changes. Docs and setup only; no code. Installing is the one step of a run that may need the network.
3. Run `agentsmosaic track setup-done`. It commits the step and opens the track for work.

If a setup item cannot be done, stop and tell the user.

## 3. The loop

Repeat until there is nothing left to do.

**a. Look at what is out.** Run `agentsmosaic check`. For each claimed task it gives a verdict:

| Verdict | What to do |
|---|---|
| `finished` | Its worker ended it. Land it (step c), even if no report reached you |
| `running`, `progressing` | Leave it |
| `stalled` | Nothing changed since the last check. Stop that worker, then `agentsmosaic unclaim <id> --reason "stalled"` |
| `timeout` | Past the time limit. Stop that worker, then `agentsmosaic unclaim <id> --reason "timeout"` |
| `lost` | Claimed, but its worktree is gone (an earlier session died). `agentsmosaic unclaim <id> --reason "worker lost"` |

`unclaim` is the opposite of `claim`: it takes the task back and removes the worktree. It decides where the task
goes: back to backlog if attempts remain, otherwise to awaiting input with a question for the user. Work is only
ever deleted once it has landed, so what the worker made, committed or not, is kept on a branch that `unclaim`
names. That branch is for the user to read or copy from; it is deleted when the task lands or is dropped. The
next attempt starts fresh from the integration branch, not from the kept branch. Never message a running worker
to ask how it is doing.

**b. Dispatch.** Run `agentsmosaic status`, then `agentsmosaic ready`.

- If the board shows `PAUSE`, or the token budget is passed: stop dispatching, let running workers finish and land
  them, then report to the user why (tasks that ended unfinished, or the budget), and ask whether to continue.
- If the board shows `STOP`: too many landings did not go through at once. They hit a conflict, which means the
  plan has overlapping tasks, or their commit was rejected, which means the readiness checks miss what the repo's
  commit hooks check. Something is wrong with the track, and going on would repeat it. Stop dispatching, let
  running workers finish and land them, and bring it to the user. Do not ask whether to simply continue: the user
  re-plans the remaining tasks, fixes the checks, closes the track as it is, or raises
  `limits.stop_after_troubled_landings` on purpose.
- For each task marked `READY`, in the order listed: `agentsmosaic claim <id>`. It commits the claim, creates the
  worktree and prints the worktree path and the model and effort to run with. If it refuses, it says why; move on.
- Spawn one `mosaic:worker` agent per claimed task, in the background, with the printed model and effort. Spawn
  the workers of one round together so they run in parallel. The prompt is minimal:

  ```
  Task <id>. Worktree: <path>.
  Start with: agentsmosaic -C <path> show <id>
  ```

  Add nothing about how to do the task. If a claim printed a worktree setup warning, pass it on in one line.

**c. Land.** When a worker reports back, run `agentsmosaic land <id> --tokens <its reported token use>`.

- It puts the task on the integration branch as one commit that carries the code and the task's new state, adds
  the worker's notes to the track file, and removes the worktree.
- Land one task at a time, in the order the workers reported.
- A worker hands over a branch that is already up to date and checked, so a landing normally just goes through.
- If it refuses because the worker did not finish, send a new worker to the same worktree once. If that fails too,
  `agentsmosaic unclaim <id> --reason "..."`.
- If it stops on a conflict, another task landed in the moment between this worker's last update and now. This
  is rare. You resolve it yourself: follow [conflicts.md](conflicts.md).
- If it stops because the commit was rejected, a commit hook of the repo did not accept the work. The landing is
  left in progress and the hook's output is printed. If the fix is plain and small (formatting, a lint remark),
  make it in the main checkout and run `agentsmosaic land <id> --continue`. The tool tries the commit a limited
  number of times (`limits.landing_attempts`). If the fix is not plain, or the last attempt failed: run
  `agentsmosaic land <id> --abort`, then
  `agentsmosaic unclaim <id> --reason "commit rejected: <what the hook said>" --to awaiting_input`, and log it.
  The worker's finished work stays on the kept branch for the user. Never get around a hook.
- If it refuses because git hooks or config changed, stop and show the user the changes. Do not pass
  `--accept-fingerprint` without their say-so.
- If a landed task's notes say the plan or the intent is wrong, stop dispatching and bring it to the user.

Then go back to (a).

**d. Waiting.** While workers are out and nothing is ready, wait for their reports. If you can schedule your own
wake-up, set one for the configured check interval (`limits.check_after_minutes` in `agentsmosaic config`), so a
stuck worker is noticed even when nothing reports.

## 4. When nothing is ready and nothing is claimed

- **Tasks are awaiting input:** put their questions to the user now, together, as the `/mosaic:answer` skill
  describes (ask with AskUserQuestion where the options are clear; record each answer with
  `agentsmosaic answer <id> --text "..."`). Answered tasks return to backlog; go back to the loop. If the user
  prefers to answer later, go on to closing; the open questions are listed in the report.
- **Backlog tasks remain that cannot start** because they depend on dropped or unanswered tasks: they stay, and
  the report lists them.
- **Otherwise:** close the track.

## 5. Close

Follow [closing.md](closing.md): run the closing checks, the seam review, the fingerprint check, write the pull
request description, close the track, and give the summary report.

## Judgment calls go in the log

The tool logs every claim, landing and unclaim. Add a written entry whenever you decided something yourself:
`agentsmosaic log "<what you decided and why>"`. Always log how you resolved a conflict,
a task you held back, and a stop you made.
