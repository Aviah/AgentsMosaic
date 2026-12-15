# Writing a task

A task file is created with `agentsmosaic create`, which writes the frontmatter and all the headings. You fill in
four sections. The rest belong to the worker.

## The command

```
agentsmosaic create --title "<title>" --type <type> --scope focused|broad --area <area>
                    [--depends-on <task ids>] [--priority low|normal|high] [--rules <spec rule ids>]
```

| Field | What to give |
|---|---|
| `title` | What changes, as a short phrase: "Fix incorrect error message on failed login" |
| `type` | `bug`, `feature`, `improvement`, `refactor`, `docs`, `test` or `chore` |
| `scope` | `focused`: one place or one piece of functionality. `broad`: many files or the architecture, however simple the change |
| `area` | Where it works, as a lowercase name: `user_authentication`, `public_api`. Tasks of the same area never run together |
| `depends-on` | The ids of tasks that must be done first |
| `rules` | When the track uses specs: the ids of the rules this task implements |

Do not write ids, filenames or dates yourself; the tool generates them.

## The four sections

- **`## Goal`**: why this task exists. One or two sentences on the purpose, with the background a newcomer needs.
- **`## Current behavior`**: what the system does today, in the part this task touches.
- **`## Planned change`**: what should be different, described thematically.
- **`## Expected outcome`**: what will be observably true when it is done. The worker verifies against this, so
  make it checkable.

## Style

- Describe intent, not implementation. No line-by-line steps, no code, no prescribed design: the worker decides
  how, after recording alternatives.
- Name what the task touches in words a reader of the codebase will recognize. Point to a module or a concept when
  the worker could not find the place otherwise; do not list every file.
- Write for a reader with no context. Define a term the first time, and say what a thing is when its name does not.
- Leave `## Alternatives`, `## Rationale`, `## Questions`, `## Result` and `## Notes for the track` empty.

## Example

```markdown
## Goal

People who mistype their password are told their account is locked, which sends them to support for nothing. The
message should say what actually happened.

## Current behavior

A failed login returns the same "account locked" message for a wrong password and for a locked account.

## Planned change

Tell the two cases apart in the login response: a wrong password gets its own message, and "account locked" is
shown only when the account is locked.

## Expected outcome

Logging in with a wrong password shows "Incorrect email or password". Logging in to a locked account still shows
the locked message. No other login behavior changes.
```
