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

Every setting is optional. These are the defaults:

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
planner:
  model: fable
  effort: high
alternatives:                 # how many alternatives a worker records
  focused:
    min: 2
    max: 2
  broad:
    min: 2
    max: 4
  limits:
    min: 1
    max: 4
allow_demanding: true
on_conflict: resolve          # or stop
worktree_setup: ""            # for example: uv sync --offline
when_finished: []             # add open_pr to let the session push and open the pull request
limits:
  parallel_workers: 4
  check_after_minutes: 15
  worker_timeout_minutes: 45
  task_attempts: 2
  track_tokens: null
  pause_after_unfinished: 10
  landing_attempts: 2
  stop_after_troubled_landings: 3
```

What each one is for:

| Setting | Why it is there |
|---|---|
| `specs` | With a specs folder, the specs are the contract: a track can start from spec commits and tasks name the rules they implement. Without one, your existing tests are the contract. |
| `profiles` | Fits the cost to the task. A focused task changes one place, and a cheaper model does it well. A broad task reaches across the code and gets a stronger one. `demanding` is for a task the planner marks as hard, whatever its reach. |
| `planner` | The planner runs once per track and every worker builds on its plan, so a weak plan costs more than a strong planner does. |
| `alternatives` | A worker records the alternatives it considered before it chooses one. That keeps it from taking the first idea and leaves its reasoning for the review and for you. `limits` are the bounds that no track's recommendation can pass. |
| `allow_demanding` | Set it to `false` to keep the cost down: a task marked as demanding then runs with the profile of its scope. |
| `on_conflict` | Who combines two changes that conflict at landing. `resolve`: the lead, because such a conflict is a rare race and usually small. `stop`: only you. |
| `worktree_setup` | A new worktree has the code but no installed environment. This command makes the project runnable there, so the worker can run your checks. |
| `when_finished` | What the session may do by itself when a track is closed. Empty means nothing leaves your machine. |
| `limits.parallel_workers` | More workers finish sooner. They also load your machine and your account more, and race more often at landing. |
| `limits.check_after_minutes` | When the lead first looks at a worker that has not reported. Before that, silence is normal. |
| `limits.worker_timeout_minutes` | A worker past it is told to stop and its task is taken back, so a stuck worker does not spend tokens for hours. A task that needs longer is usually too big. |
| `limits.task_attempts` | A task that failed this many times has a problem in the task itself, so it comes to you instead of going to one more worker. |
| `limits.track_tokens` | A token budget for one track. Once it is passed, the lead stops dispatching and asks you. `null` means no budget. |
| `limits.pause_after_unfinished` | Many tasks that ended dropped or waiting for your input mean the plan does not fit the code, or needs your decisions first. The board shows `PAUSE` and the lead asks you. It clears as you answer the tasks. |
| `limits.landing_attempts` | See below. |
| `limits.stop_after_troubled_landings` | See below. |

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
| | Take a task back (`unclaim`) | one commit; the worktree and task branch are removed, and what the worker made is kept on a branch `mosaic-kept/<task>-<attempt>` |
| | Answer, drop, close, back out of a landing | one commit each |
| A worker, in its own worktree only | Commit its work | `git add`, `git commit` |
| | Bring its branch up to date before finishing | `git merge` of the integration branch |

A worker's work is deleted only once it has landed. When a task is taken back instead (the worker stalled or
timed out, or the lead gave up on the landing), everything the worker made, committed or not, stays on a
`mosaic-kept/` branch for you to read or copy from, and the task's question names it. Uncommitted work is saved
there the way `git stash` saves it: as a commit on no working branch, without running commit hooks, because it
is kept, not landed. The tool deletes these branches when the task lands in a later attempt or is dropped. Any that remain when the
track is closed are listed in the closing report, and deleting them is yours: `git branch -D <branch>`.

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
