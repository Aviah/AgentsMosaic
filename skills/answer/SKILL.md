---
name: answer
description: Go through the questions of AgentsMosaic tasks that are awaiting input, record the developer's answers in the task files, and return the tasks to backlog. Takes an optional track id or name.
argument-hint: [track id or name]
disable-model-invocation: true
---

# Answer tasks awaiting input

Track: $ARGUMENTS

Tasks end in `awaiting_input` when a worker needs a decision, or when a task could not be completed within its
limits. Each has its question in its file. You put the questions to the user and record the answers. You decide
nothing yourself.

## 1. Find the questions

- With a track named: `agentsmosaic track switch <track>`.
- Run `agentsmosaic status`. The board lists the tasks awaiting input. If there are none, say so and stop.

For each, read the task file under `.mosaic/awaiting_input/`: `## Questions` holds the decision needed, why it
matters and the options; `## Alternatives` holds what the worker already analysed.

## 2. Ask

Take the tasks one at a time, or together when the questions are related.

- Give the user the task's title, the decision needed, why it matters, and the options, in a few lines.
- Where the options are clear, ask with AskUserQuestion, with the worker's options as the choices. Otherwise ask
  in plain text.
- Do not steer. If you see a consideration the worker missed, say it once, briefly.
- If the user wants to leave a question for later, skip it.

## 3. Record

For each answer, decide with the user what it means for the task:

| The answer | Command |
|---|---|
| A decision; the task should go ahead | `agentsmosaic answer <id> --text "<the answer, in the user's words>"` |
| The task should not be done | `agentsmosaic drop <id> --reason "<why>"` |
| The task needs the stronger profile | Add its id to `demanding` in the track file, then `agentsmosaic answer <id> --text "retry with the stronger profile"` |
| The task must be split or re-planned | `agentsmosaic drop <id> --reason "to be re-planned: <what>"`, and tell the user to run `/mosaic:plan` for the new breakdown, or create the replacement tasks with them now |

`answer` writes the answer under the task's `## Questions`, returns the task to backlog and commits. A later
worker starts from the question, the answer and the recorded alternatives.

If you edited the track file, commit it with `agentsmosaic track plan-done`.

## 4. Finish

Tell the user which tasks went back to backlog, which were dropped, and which are still open. If tasks are back in
backlog, `/mosaic:work` continues the track.
