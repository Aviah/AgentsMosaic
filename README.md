<p align="center">
  <img src="assets/icon.png" alt="AgentsMosaic icon" width="160">
</p>

# AgentsMosaic

File-based, in-repo task management for parallel agents, as a Claude Code plugin.

You describe what you want. A planner breaks it into small, self-contained tasks. Worker agents carry them out in
parallel, each in its own git worktree with only its task in context. Everything is stored as files in your repo
and committed, so after any interruption the repo shows exactly where things stand.

> **Status: early, under active development.** The file layout and commands may still change. Use it only on a
> repo you can afford to lose: a fresh clone or one with a backup.
>
> The plugin writes to your repo and makes commits in it. Its agents work with Claude Code's own tools, so what
> they can reach outside the repo is set by your Claude Code permissions and sandbox, not by this plugin.

## How it works

**Capture intent → plan a track → work on it.**

- A **track** is one piece of work: one integration branch, delivered as one pull request.
- A **task** is a ticket: a goal, a little background, what should change, and what will be true afterwards. A
  worker needs nothing else to do it.
- The **planner** (a strong model) studies the code and writes the tasks and their dependencies.
- The **lead** is your main session. It is administrative: it claims tasks that are ready, hands each to a worker,
  and lands the results.
- A **worker** does one task in its own worktree. It records the alternatives it considered and why it chose one,
  brings its branch up to date, runs the repo's checks, and finishes.
- A **reviewer** checks the plan against the intent before work starts, and the combined result at the end.

A task is always in one of five folders, and the folder is its state:

```
.mosaic/
  backlog/  claimed/  awaiting_input/  done/  dropped/
  tracks/         one file per track, plus the lead's log and the pull request description
  config.yaml
  run/            worktrees and local state; not committed
```

A task that needs your decision goes to `awaiting_input` and does not block the others.

## Requirements

- Claude Code, with subagents available.
- git 2.23 or later.
- [uv](https://docs.astral.sh/uv/), and Python 3.14 installed through it: `uv python install 3.14`.
  `/mosaic:setup` checks both.

The tool needs nothing else: its one library, PyYAML, ships inside the plugin. Each call runs offline. It runs
uv without a cache, unless you point `UV_CACHE_DIR` at a writable folder.

## Install

```
/plugin marketplace add Aviah/agentsmosaic
/plugin install mosaic@agentsmosaic
```

Or try it from a local copy: `claude --plugin-dir /path/to/agentsmosaic`.

Then check that the tool can run. In Claude Code, ask it to run:

```
agentsmosaic --version
```

It prints the version when uv and Python 3.14 are in place, and says what is missing when they are not. Until
they are, the plugin's hooks do nothing, and each session starts with a one-line notice.

## Commands

| Command | What it does |
|---|---|
| `/mosaic:setup` | Once per repo: creates `.mosaic/` and proposes the settings |
| `/mosaic:plan <text>` | Captures an intent and plans a track. Also `-f <file>`, or `--specs <commit or range>` |
| `/mosaic:work [track]` | Runs the track: dispatches workers, lands results, closes. Also continues after an interruption |
| `/mosaic:answer [track]` | Walks you through the questions of tasks awaiting input |
| `/mosaic:status [track]` | Shows the board |

A typical run:

```
/mosaic:setup
/mosaic:plan Move reminder sending from the cron job to the job queue
   ... answer a few questions, review the task breakdown ...
/mosaic:work
   ... workers run; at the end you get a report and a branch to review ...
```

Two kinds of track: a **change** (behavior changes) and a **refactor** (how it works changes, what it does must
not). For a refactor, the plan pins down what must not change, which code is legacy, and what replaces it.

## Configuration

`.mosaic/config.yaml` is committed. Personal overrides go in `.mosaic/config.local.yaml`, which is not.

```yaml
specs: false                  # or the folder that holds your specs, such as .specs
profiles:                     # which model and effort a worker gets
  focused:
    model: sonnet
    effort: medium
  broad:
    model: opus
    effort: high
  demanding:                  # for tasks the planner marks as needing more
    model: fable
    effort: high
alternatives:                 # how many alternatives a worker records
  focused:
    min: 2
    max: 2
  broad:
    min: 2
    max: 4
on_conflict: resolve          # or stop
worktree_setup: ""            # for example: uv sync --offline
when_finished: []             # add open_pr to let the session push and open the pull request
limits:
  parallel_workers: 4
  check_after_minutes: 15
  worker_timeout_minutes: 45
  task_attempts: 2
  pause_after_unfinished: 10
  landing_attempts: 2
  stop_after_troubled_landings: 3
```

`stop_after_troubled_landings` is a sign that something is wrong with the track, not a pause to click through.
A landing should go through at once. Two things can get in its way: a conflict, which should be a rare race
between two workers, and a commit that one of your repo's commit hooks rejects, which means a worker handed over
work the hooks do not accept. When this many landings in one track ran into either, the plan has overlapping
tasks or the track's readiness checks miss what your hooks check, and there is little point in going on: the
board shows `STOP`, and the lead stops dispatching and brings it to you. Re-plan the remaining tasks, fix the
checks, close the track as it is, or, if you judge it harmless, raise the number in `config.local.yaml`.

`landing_attempts` is how many times the commit of one landing is tried. After a rejected commit the lead may fix
something small and continue; at the limit it backs out and hands the task to you.

The planner may recommend a different alternatives range or the `demanding` profile for a track. The configuration
sets the limits; a recommendation outside them is cut back, with a notice.

## What it does with git

All of it is local. Nothing pushes, pulls or fetches, and commit hooks are never bypassed.

| Who | What | Git underneath |
|---|---|---|
| The tool, for the lead | Start a track | a new branch `mosaic/<track>`, one commit |
| | Claim a task | one commit, a new branch `mosaic-task/<task>`, a new worktree under `.mosaic/run/worktrees/` |
| | Land a task | one commit on the integration branch (a squash of the task branch); the worktree and task branch are removed |
| | Release, answer, drop, close, back out of a landing | one commit each |
| A worker, in its own worktree only | Commit its work | `git add`, `git commit` |
| | Bring its branch up to date before finishing | `git merge` of the integration branch |

Like a developer before asking for a merge, each worker updates its branch and re-runs the checks, so a landing
normally just goes through. If another task landed in the moment between, the lead resolves that conflict itself.

Permission rules that let a run proceed without prompts:

```
Bash(agentsmosaic:*)
Bash(git add:*)
Bash(git commit:*)
Bash(git merge:*)
```

Every other state-changing git command can stay restricted, `git push` above all.

## Security

Read this before a long run.

- **Agents run code.** Workers run your tests and edit files. Run the session in Claude Code's sandbox.
- **`.git` must be readable and writable.** Commits, branches and worktrees need it, and the plugin cannot grant
  that to itself. It also means a process in the session could change git hooks or git config, which run code on
  your machine later.
- **The plugin watches for that.** It records a fingerprint of `.git/hooks` and the local git config when a track
  starts, checks it at every landing and at close, and stops if anything changed.
- **Permission rules are a guide rail, not a boundary.** They keep agents on the intended path. The sandbox is the
  boundary.
- **Deliver through a pull request.** The result is a branch. Review it like any contribution before it reaches
  your main branch. The plugin never pushes unless you set `when_finished: [open_pr]`, and then it asks first.

### The safest way to run it

Clone the repo a second time and run the plugin there. A track is long work, so a clone is cheap next to it.

1. `git clone <url> work-copy`, and run Claude Code in `work-copy`.
2. When the track is closed, push the integration branch from `work-copy` and open a pull request.
3. Review and merge it. Your everyday clone only ever receives reviewed commits; nothing from the work copy's
   `.git` reaches it.

### Checking a repo by hand after a run

```
agentsmosaic fingerprint check                     # hooks and config against the recorded state
ls -la .git/hooks                                  # anything that is not a .sample file
git config --local --list                          # look for hooksPath, alias, pager, sshCommand, filter
git worktree list                                  # only your own checkouts should remain
git log --oneline <baseline>..mosaic/<track>       # what the track added
```

## Specs

If your repo keeps specs as files (for example with SpecMarshal), set `specs` to their folder. A track can then
start from spec commits (`/mosaic:plan --specs <range>`), tasks name the rules they implement, and workers never
edit specs. AgentsMosaic does not need SpecMarshal and works without specs.

## Development

The tool is the Python package in `lib/agentsmosaic/`. `bin/agentsmosaic` is a small launcher that runs it with
uv and Python 3.14. PyYAML is bundled in `lib/agentsmosaic/_vendor/`; its README says how to update it.

```
uv sync                         # the development environment: pytest and ruff
uv run pytest                   # the tests
uv run ruff check               # lint
uv run ruff format              # format
claude plugin validate . --strict
```

## License

MIT. See [LICENSE](LICENSE).
