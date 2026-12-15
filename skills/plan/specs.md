# Working with a specs directory

This applies only when `specs` in `.mosaic/config.yaml` names a directory. The specs there describe what the
system does. AgentsMosaic reads them; it does not write them, with one exception at close.

It works with any specs kept as files in that directory. Where the files follow the SpecMarshal format (numbered
rules such as `FINE-R1`, scenarios such as `FINE-S1`, review pages under `reviews/`), a few extra things are
used; they are marked below and skipped when the format is different.

## Reading spec commits as intent

A change to the specs is a statement of intent: the code must now do what the specs say.

1. Read the diff of the specs directory for the commits the user named: `git diff <first>^..<last> -- <specs dir>`
   for a range, or `git show <commit> -- <specs dir>` for one commit.
2. From the diff, list what was added, changed and removed. In SpecMarshal format these are rules and scenarios,
   each with its id.
3. If the diff includes a review page, read it: it summarizes the change in plain words and lists open questions.
4. Check that the change was approved. A SpecMarshal review page carries a status; if it is not "approved", tell
   the user and ask whether to go on.
5. The last commit is the track's spec commit. Pass it to `agentsmosaic track create --specs-commit`.

The track's `## Intent` then says, in a few lines, what behavior changes, and points to the spec commits. Do not
copy the specs into the track file.

## One pinned version

The track records the last specs commit it considers. The planner, the lead and every worker work against the
specs as of that commit. A spec change made after it belongs to a new track.

## In the plan

- **Coverage.** Every added, changed or removed rule is delivered by at least one task. In SpecMarshal format, put
  the rule ids in the task's `rules` field (`agentsmosaic create ... --rules FINE-R1 FINE-R3`).
- **Tests.** A task that implements a rule also writes or updates the tests for its scenarios. In SpecMarshal
  format, each test carries the scenario's id in its name or docstring, and a removed scenario takes its test with
  it. Say so in the track's guidelines.
- **Refactor tracks.** The specs of the affected areas are the contract: no rule may change its meaning. Before
  the code moves, every scenario of the rules the refactor touches needs a test that passes on the current code;
  plan the missing ones as `first` tasks.

## Workers never edit specs

Only the developer changes specs, before the track. A worker who finds that a spec is wrong (the code does
something else, or a rule cannot be met) does not correct it: it ends its task as awaiting input with the finding,
or reports it under `## Notes for the track` if the task can still be completed.

## At close

- Closing checks include running the tests of the changed scenarios.
- SpecMarshal format only: if the spec change has a review page, the lead sets its status line to "implemented".
  That is the only thing AgentsMosaic writes in the specs directory.
- Specs, code and tests reach the main branch in the same pull request, in separate commits: the spec commits
  first, then one commit per task.
