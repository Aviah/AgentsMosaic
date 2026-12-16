---
name: setup
description: Set up AgentsMosaic in this repo - create the .mosaic/ folder and its config, and check that git and permissions allow the plugin to work. Run once per repo.
disable-model-invocation: true
---

# Set up AgentsMosaic in this repo

Do these steps in order. Stop and tell the user if one fails.

## 1. Check the ground

- Confirm this is a git repo with at least one commit (`git rev-parse --short HEAD`). If it is not, say so and stop.
- Check that the tool can run: `agentsmosaic --version`.
  - If it says uv was not found, tell the user to install uv (https://docs.astral.sh/uv/) and stop.
  - If it says no Python 3.14 was found, ask the user to run `uv python install 3.14`. It downloads Python once,
    into uv's own folder outside the repo. A sandboxed session usually cannot do that, so suggest they type it
    with the `!` prefix, which runs it in the session as their own command. Then run `agentsmosaic --version`
    again.
- If the working tree has uncommitted changes, tell the user; the setup commit only includes `.mosaic/`, but a clean
  tree is needed later to start a track.
- If `.mosaic/` already exists, say so, run `agentsmosaic validate`, report the result, and skip to step 4.

## 2. Create the folder

Run `agentsmosaic init`. It creates `.mosaic/` with the state folders, a config file and an ignore file, records a
fingerprint of the repo's git hooks and config, and commits `.mosaic/`.

If it fails because git cannot write (a sandbox that blocks `.git`), tell the user plainly: the plugin needs `.git`
to be readable and writable, and it cannot change that setting itself.

## 3. Propose the settings that depend on this repo

Look at the repo and propose values for `.mosaic/config.yaml`. Ask the user to confirm each before writing it.

- **`worktree_setup`**: the command that prepares a fresh worktree so the project's tests can run there. Propose
  it from what the project uses, for example `uv sync --offline` for a uv project or `npm ci --offline` for npm.
  Explain the alternative: leaving it empty makes workers share the main checkout's environment, which is only
  safe when the project is not installed into that environment pointing at the main checkout's source.
- **`specs`**: if the repo has a `.specs/` folder, propose `specs: .specs`. Otherwise leave it `false`.

Mention that models, limits and the alternatives range have defaults that can be changed in the same file, and that
personal choices go in `.mosaic/config.local.yaml`, which is not committed. Do not list every setting.

If you changed the config, run `agentsmosaic validate`, then run `agentsmosaic init` again: it commits the
changed files under `.mosaic/` and nothing else.

## 4. Tell the user what to allow

The lead works through the `agentsmosaic` command, which makes every claim, branch, worktree and landing itself.
Workers also use three git commands inside their own worktree: they commit their work and merge the integration
branch into their task branch before finishing. Nothing ever pushes or contacts a remote. Show the user these
permission rules to add to their settings, so the lead and the workers are not stopped by prompts:

```
Bash(agentsmosaic:*)
Bash(git add:*)
Bash(git commit:*)
Bash(git merge:*)
```

Say that every other state-changing git command, `git push` above all, can stay restricted, and that you cannot
add the rules for them.

## 5. Point to the next step

Tell the user: `/mosaic:plan <what you want>` captures an intent and plans a track. For long runs, the README
recommends working in a separate clone of the repo; mention it in one line.
