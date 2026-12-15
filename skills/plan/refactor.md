# Planning a refactor track

A refactor changes how the system works. What it does stays the same. Read this with
[grounding.md](grounding.md); it adds what is specific to refactors.

## What must be settled before the breakdown

These come from the developer and go into the track file. If one is missing, ask; do not fill it in yourself.

- **Constraints.** What must not change: observable behavior, public interfaces. What must not be used: the old
  mechanism and the modules and helpers that belong to it.
- **Legacy and shared.** Which code is on its way out, and which utilities, models and interfaces survive and may
  be used. Workers are surrounded by the old code and will reach for it unless told what is off limits.
- **Old to new.** For every old mechanism, a clear answer to "what replaces it?". If there is none, the design is
  not ready.
- **Cutover.** Replace directly, in stages, or run old and new side by side behind a switch. This is the
  developer's decision; plan around it.
- **A behavior the new mechanism cannot keep.** Sometimes the change forces one: a call that used to return a
  result now returns only an identifier. That is stated in the intent and agreed up front. It is never hidden, and
  the design is never bent to avoid saying it. When the repo uses specs, it is a spec change made before the track.
- **Existing data.** Whether stored data or schemas must be migrated, and when.

## The contract

A refactor is checked against a statement of what "the same behavior" means.

- With specs: the specs of the affected areas are the contract. See [specs.md](specs.md).
- Without specs: the existing tests. Tests that check the old mechanism instead of the behavior will break by
  design; note which ones, so workers rewrite them to test the behavior and do not treat the failure as a bug.
- With neither covering the affected code: baseline tests come first. Plan them as tasks in the track's `first`
  list. They exercise the behavior from outside and pass on the current code, so that passing afterwards means
  something.

## Three shapes

| Shape | What it is | Order | How it is verified |
|---|---|---|---|
| Cleanup | Same behavior, same mechanism, clearer code in a bounded area | Renames, then extractions, then deletions, so each extraction is proven before the old code goes. One logical change per task | Existing tests, and a re-read of the result as a newcomer |
| Migration | Same behavior on a different mechanism | Tasks ordered so the system works after each lands. Removing the old code is the last tasks | The contract |
| A change across many places | One change repeated at many sites, each treated the same way | Alone, through the `first` list. Done by a script or rewrite tool where the project has one | A search that finds no site left in the old form |

A track can combine them: a migration often contains a change across many places.

The aim of a cleanup is specific: afterwards, an agent reading the code can understand what it does, find what it
needs, and change it without breaking something it does not know about. Judge "cleaner" by that, not by taste.

## Planning rules

- **Plan from the contract and the intent, not from the old structure.** Read the old code to learn what the
  system does. Do not carry its shape into the task list.
- **Keep the system working between tasks.** After each task lands, the integration branch builds and its tests
  pass. A step that can only be judged in real use ("ran in production for a week") is a boundary between two
  tracks, not a task.
- **No behavior change rides along.** A bug found while planning is a separate task, marked as a bug, or a
  separate track. So is an improvement that adds behavior.
- **Behavior the contract does not mention** is reported to the developer. It is neither silently kept nor
  silently dropped.
- **Project docs first.** If a project doc describes the old way, list the edit under `## Setup`, so the lead
  changes it before the first worker reads it.
- **Do not over-build the new mechanism.** Three rules to move are three rules moved, not a framework.
- **End state.** The last tasks delete the replaced code, and the closing checks search for leftover references to
  anything on the legacy list, including strings, configuration and prompts.

## What goes into the track's guidelines for workers

Workers also receive a short tactical guide for refactor tasks, so do not repeat general rules. Write what is
specific to this track: the pattern to follow, the names of the surviving utilities, the modules that must not be
imported, and how to tell the old form from the new at a glance.
