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

1. Read the conflict report that `land` printed; `agentsmosaic conflict` shows it again. For each file it gives
   the kind of conflict, the landed task it collides with, and what each side did to the file since they parted.
   Then open the files that have conflict markers.
2. To know what each side intended, read the two task files: the incoming task's, and the landed one the report
   names (under `.mosaic/done/`). Read only what the conflict needs.
3. Edit the files so the landed change is intact and the incoming change is applied on top of it. Remove the
   markers.
4. Run the track's readiness checks (`agentsmosaic track show`, section `## Readiness checks`) on the result.
5. Run `agentsmosaic land <id> --continue --resolved <files>`, naming every conflicted file you resolved. The
   tool does the git work; you run no git. It refuses if a conflicted file is not named, or if a named file still
   has markers.
6. Log it: `agentsmosaic log "conflict between <id> and <other id> in <files>: <how you resolved it>"`.

You get one attempt. If it does not work out, back out as described below.

### Conflicts with no markers

Some conflicted files have no markers in them; the report says which. Nothing in the file shows the conflict, so
decide what the file should be before you name it as resolved:

- **One task deleted the file and the other changed it.** The file is there, in the changed version. If the
  landed task deleted it, it normally stays deleted: delete the file. If the landed task changed it and the
  incoming task deleted it, the landed change normally stays: keep the file. If that defeats the incoming task,
  the two tasks want different things; see below.
- **A binary file** (an image, for example). The landed version is in place and the incoming one is not in the
  folder. If the landed version is right, name the file as resolved. If the incoming task's version is needed,
  do not resolve it; back out as described below.

A file that is meant to contain lines starting with `<<<<<<<` or `>>>>>>>` (a document about git, test data) is
refused as still having markers. Add `--allow-markers` once you are sure the real markers are gone.

## When you should not resolve it

- **The two tasks want different things:** keeping one change defeats the purpose of the other. Run
  `agentsmosaic land <id> --abort`, then
  `agentsmosaic unclaim <id> --reason "conflicts with the intent of <other id>" --to awaiting_input`, and log it.
  The user decides.
- **The readiness checks fail after your resolution** and the cause is not plain: back out the same way and
  unclaim the task to awaiting input, with what you found as the reason.

In both cases the worker's finished work is not lost: `unclaim` keeps it on a branch and names it in the task's
question.

## When it keeps happening

A conflict at landing should be a rare race. The board counts the landings that did not go through at once, as a
sign of the track's health: those that hit a conflict, resolved or backed out, and those whose commit was
rejected. At the configured limit (`limits.stop_after_troubled_landings`) it shows `STOP`: the plan has tasks
that overlap, and there is no point in going on like this. Stop dispatching and bring it to the user. The `STOP`
stays; it is the user who re-plans, closes the track, or raises the limit.
