# The track file

`.mosaic/tracks/<id>_<name>.md` describes one track: one piece of work, on one integration branch, delivered as one
pull request. `agentsmosaic track create` writes it with empty sections. The developer may edit it before work
starts.

## Frontmatter

| Field | Set by | Meaning |
|---|---|---|
| `id`, `name`, `branch`, `created_at` | the tool | Do not change |
| `kind` | at creation | `change` (behavior changes) or `refactor` (behavior stays the same) |
| `baseline_commit` | the tool | The commit the track started from: the rollback point |
| `specs_commit` | at creation | The last specs commit the track considers, or null |
| `first` | the planner | Task ids that must all be done before anything else is dispatched; they run one at a time |
| `demanding` | the planner | `all`, or a list of task ids, that need the stronger execution profile. Empty when the track is routine |
| `alternatives` | the planner | Optional: `min` and `max` alternatives a worker records, for this track. Leave null to use the configured defaults |
| `setup_done`, `closed_at` | the tool | Do not change |

Example:

```yaml
first:
  - k3m8z1q4
demanding:
  - r8n4k2z7
alternatives:
  min: 2
  max: 3
```

The configuration sets hard limits. A recommendation outside them is clamped, and `agentsmosaic track plan-done`
says so.

## Sections

| Section | Written by | Holds |
|---|---|---|
| `## Intent` | with the developer | What the track is for and what is in and out of scope. Required |
| `## Guidelines` | the planner | The decisions and conventions every task follows. Short, and written for a worker with no context |
| `## Constraints` | with the developer | Refactor tracks: what must not change, and what must not be used. Required for a refactor |
| `## Legacy and shared` | the planner | Refactor tracks: which code is legacy (do not follow, do not import), and which survives and may be used |
| `## Old to new` | the planner | Refactor tracks: for each old mechanism, what replaces it |
| `## Cutover` | with the developer | Refactor tracks: replace directly, in stages, or side by side behind a switch |
| `## Setup` | the planner | What the lead does before the first task: exact edits to project docs, libraries to install, configuration changes |
| `## Readiness checks` | the planner | The repo's routine check commands. Every worker runs them before finishing, and the lead runs them at close. Required |
| `## Closing checks` | the planner | Extra checks for the track as a whole, run by the lead when all tasks have landed |
| `## Supporting material` | anyone | Background the developer supplied. Not authoritative |
| `## Recommendation` | the planner | One line of reasoning for each `demanding` choice and for the alternatives range |
| `## Notes` | the tool | Notes from workers, added as tasks land. Do not write here |

Workers receive Guidelines, the refactor sections, Notes and the readiness checks with every task, so keep them to
what a worker needs.

## Setup

Be exact, because the lead applies this without studying the code:

- **Project docs.** When a project doc (such as CLAUDE.md) describes something this track changes, say which file
  and section, and what it should say instead, or that it is to be marked as outdated. Agents follow what they
  read, so stale instructions would steer workers back to the old way.
- **Libraries and configuration.** Name each library with the command that installs it, and each configuration
  change.

Write "Nothing." when there is nothing to do.

## Readiness checks

These define "ready" for every task, the same for a worker and for the lead. Take them from the repo's own policy
for commits, merges and pull requests: its lint, type-check and test commands, as found in its docs and CI setup.
Write them as commands that can be run from the root of a worktree, one per line. Leave out none of the repo's
routine checks. If the full test suite is too slow to run for every task, say which part a worker runs; the lead
still runs everything at close.

If the repo has commit hooks (`.git/hooks`, a pre-commit configuration, or the like), include what they check.
Every landing is a commit, so the hooks run on it. A worker that did not run their checks hands over work the
landing cannot commit.

## Closing checks

Checks that only make sense for the track as a whole, in addition to the readiness checks: a search that must find
no remaining use of a legacy name, or a check of a claim the intent makes ("this makes X faster"). Write "Nothing
more." when there are none.
