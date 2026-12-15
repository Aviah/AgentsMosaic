---
name: plan
description: Capture an intent and plan it as an AgentsMosaic track - a set of self-contained tasks with dependencies, on its own integration branch. Takes the intent as text, as a file (-f <path>), or as spec commits (--specs <commit or range>).
argument-hint: <intent text> | -f <file> | --specs <commit or range> [extra text]
disable-model-invocation: true
---

# Plan a track

The request: $ARGUMENTS

You capture the intent with the user, then hand the breakdown to the planner agent, have it checked, and stop for
the user's review. You write no code in this skill.

If `.mosaic/` does not exist, tell the user to run `/mosaic:setup` first and stop.

## 1. Read the intent

The request comes in one of these forms. With no argument, ask the user what they want.

| Form | What to do |
|---|---|
| Plain text | That text is the intent. |
| `-f <path>` | Read the file; it is the intent. Text after the path is extra direction. |
| `--specs <commit or range>` | The intent is the change to the specs in those commits. See below. |

For `--specs`: run `agentsmosaic config` and read `specs`. If it is false, tell the user that spec handling is off
in `.mosaic/config.yaml` and stop. Otherwise read [specs.md](specs.md) and follow its "Reading spec commits as
intent". The last commit of the range is the track's spec commit.

## 2. Settle what is open

Decide the kind of track:

- **change**: behavior changes (a feature, bug fixes).
- **refactor**: how the system works changes; what it does must stay the same.

Then ask the user about anything the intent leaves open that the planner cannot find in the code: what happens at
the edges, what is in and out of scope, which behavior matters most. Do not ask how to build it. Keep to the
questions that change the plan.

For a **refactor**, also settle these, and read [refactor.md](refactor.md) first:

- what must not change (behavior, public interfaces);
- what must not be used (the old mechanism, modules, helpers being replaced);
- what replaces each old mechanism;
- how to cut over: replace directly, in stages, or side by side behind a switch. This is the user's decision;
- whether the new mechanism forces any behavior to change. If it does, that change is stated and agreed now;
- whether existing data or schemas must be migrated;
- what the contract is: the specs if the repo uses them, otherwise the existing tests. If neither covers the
  affected code, baseline tests are written first.

## 3. Start the track

The working tree must be clean and on the commit the track should start from (the user's last verified commit).
Then run:

```
agentsmosaic track create --name "<short name>" --kind change|refactor [--specs-commit <commit>]
```

It creates the integration branch, switches to it, and writes the track file. Fill in the track file's
`## Intent`, and for a refactor `## Constraints`, `## Legacy and shared`, `## Old to new` and `## Cutover`, from
what was settled. [track-file.md](track-file.md) says what each section holds. Material the user supplied as
background goes under `## Supporting material`, marked as not authoritative.

## 4. Break it down

Run `agentsmosaic config` and read `planner.model` and `planner.effort`. Spawn the `mosaic:planner` agent with that
model and effort. Its prompt is short:

- the path of the track file;
- the plugin root: `${CLAUDE_PLUGIN_ROOT}`;
- anything the user said that is not in the track file.

When it returns, keep its report; do not read the task files into your own context.

## 5. Check the plan

Spawn the `mosaic:reviewer` agent and ask for a **plan check** of the track file. Send its findings back to the
planner (continue the same planner agent) to fix, and have the reviewer look again. After two rounds, stop
repeating: findings that remain go to the user in step 6.

## 6. Commit and stop for review

Run `agentsmosaic track plan-done`. It validates the plan and commits it. If it reports problems, have the planner
fix them and run it again.

Then give the user the breakdown and stop:

- the tasks: id, title, scope, and what each depends on, in the order they can run;
- what runs first and what can run in parallel;
- the planner's execution recommendation (which tasks or the whole track are `demanding`, the alternatives range)
  with its reasons, and any notices `plan-done` printed about configured limits;
- what the setup step will do (project-doc edits, new libraries);
- the readiness checks every worker will run, and the closing checks;
- open findings from the plan check, and anything the planner could not resolve.

Say that the track file and the task files can be edited before work starts, that `agentsmosaic track plan-done`
commits such edits, and that `/mosaic:work` starts the track.
