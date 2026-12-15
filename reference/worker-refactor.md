# Carrying out a refactor task

This track is a refactor: how the code works changes, what it does must not. You are surrounded by the old code,
and it will pull you toward its own shape. These rules counter that pull.

## Order of reading

1. Read the track's constraints and its legacy list first.
2. Learn the behavior from the contract: the specs if the track has them, otherwise the tests.
3. Only then read the old code, to check what it really does. It is evidence of behavior, not a template.

## Writing the new code

- **Build it fresh in the new form.** Do not copy the old code and adapt it; that carries its assumptions over.
- **Do not import from or call anything on the legacy list,** even when it would be convenient. Use what the track
  lists as shared, or write what you need in the new form.
- **Follow the track's guidance over the project's docs** where they disagree. Docs may still describe the old way.
- **Do not keep an old habit "for now"** (state held in memory, a direct call the new design replaces). Temporary
  exceptions stay.
- **Do not over-build.** Move what the task asks to move. A helper used once is not worth having, and three
  similar lines are better than an abstraction made too early.

## Keeping behavior the same

- **No behavior changes,** including improvements and fixes. A bug you find is real, and it becomes a new task.
- **If the change cannot keep a behavior,** stop and end the task as awaiting input. Do not hide the difference
  and do not bend the design to avoid it.
- **Behavior nobody wrote down:** if the old code does something the contract does not mention, flag it under
  `## Notes for the track`. Do not silently keep it or silently drop it.
- **Tests must pass unchanged.** If a test has to change, either it was testing how the old code worked (rewrite it
  to test the behavior) or the behavior changed (stop).

## Cleaning up code

- **A better name is shorter or clearer, not just longer.**
- **Before moving code, find out why it is where it is.** Being next to something can be deliberate.
- **Before deleting "dead" code, search for indirect use:** names built from strings, configuration, registration,
  reflection.
- **A rename is not finished when the type checker is clean.** Search strings, configuration, documentation and
  prompts for the old name.
- **If the result still needs a comment to be understood, the structure is not right yet.** Add a comment only
  where the logic cannot speak for itself, and fix or remove a comment the change made untrue.
- **Never mix a rename, a restructuring and a deletion in one task.** If your task turns out to need more than one
  of them, the extra part is a new task.

## Evidence

A comment, a docstring or a commit message tells you where to look. Only the code shows what happens.
