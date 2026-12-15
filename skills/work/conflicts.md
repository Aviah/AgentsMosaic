# A conflict while landing

`agentsmosaic land <id>` stopped and listed the conflicting files. The landing is left in progress in the main
checkout, and no other task can land until it is finished or backed out.

This should be rare. Every worker brings its branch up to date and re-runs the checks before it finishes, so a
conflict here means another task landed in the short time between that worker's last update and now.

First run `agentsmosaic config` and read `on_conflict`. If it is `stop`: run `agentsmosaic land <id> --abort`, tell
the user which task and which files, and wait for their decision.

If it is `resolve`, you resolve it yourself, now. Do not hand it to a worker: while a worker resolved it, more
tasks would land and the result could conflict again.

## The rule of priority

What has already landed on the integration branch stays as it is. The incoming task's change is applied on top of
it. Never undo landed work to make the incoming change fit.

## Resolve

1. Open the conflicting files and look at the conflict markers.
2. To know what each side intended, read the two task files: the incoming task's, and the one whose landed change
   it collides with (under `.mosaic/done/`). Read only what the conflict needs.
3. Edit the files so the landed change is intact and the incoming change is applied on top of it. Remove the
   markers.
4. Run the track's readiness checks (`agentsmosaic track show`, section `## Readiness checks`) on the result.
5. Run `agentsmosaic land <id> --continue`.
6. Log it: `agentsmosaic log "conflict between <id> and <other id> in <files>: <how you resolved it>"`.

## When you should not resolve it

- **The two tasks want different things:** keeping one change defeats the purpose of the other. Run
  `agentsmosaic land <id> --abort`, then
  `agentsmosaic release <id> --reason "conflicts with the intent of <other id>" --to awaiting_input`, and log it.
  The user decides.
- **The readiness checks fail after your resolution** and the cause is not plain: back out the same way and
  release the task to awaiting input, with what you found as the reason.

## When it keeps happening

The board counts landings that needed a conflict resolved. At the configured limit (`limits.pause_after_conflicts`)
it shows `PAUSE`: the plan has tasks that overlap. Stop dispatching and bring it to the user.
