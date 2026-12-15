"""The plugin's Claude Code hooks.

Hooks run in every session where the plugin is enabled, so each one does
nothing, quickly and silently, unless the repo uses AgentsMosaic. A hook never
fails the session: any error ends it with no output.

- ``session-start``: tells the lead about a track in progress.
- ``pre-tool-use``: inside a worker, enforces the task's time limit.
- ``subagent-stop``: a worker cannot finish while its task is still claimed.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, Optional

from . import schema
from .document import load
from .store import MOSAIC_DIR, RUN_DIR, TRACK_BRANCH_PREFIX, Repo
from .util import minutes_between, now

_WORKTREE = re.compile(r"(/[^\s\"']*?)/" + re.escape(MOSAIC_DIR) + "/" + RUN_DIR + r"/worktrees/([a-z][a-z0-9]{3,11})")
_AGENTS_FILE = "agents.json"
_DEFAULT_TIMEOUT_MINUTES = 45


def _emit(data: Dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(data))


def _find_run_dir(start: Path) -> Optional[Path]:
    """The nearest ``.mosaic/run`` at or above a folder, without calling git."""
    for folder in (start, *start.parents):
        candidate = folder / MOSAIC_DIR / RUN_DIR
        if candidate.is_dir():
            return candidate
    return None


def _read_agents(run_dir: Path) -> Dict[str, Dict[str, Any]]:
    path = run_dir / _AGENTS_FILE
    if not path.is_file():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        return {}


def _write_agents(run_dir: Path, agents: Dict[str, Dict[str, Any]]) -> None:
    (run_dir / _AGENTS_FILE).write_text(json.dumps(agents), encoding="utf-8")


def _claimed_file(worktree: Path, task_id: str) -> Optional[Path]:
    matches = list((worktree / MOSAIC_DIR / schema.CLAIMED).glob(f"{task_id}_*.md"))
    return matches[0] if matches else None


def _timeout_minutes(worktree: Path) -> int:
    try:
        from . import config

        return config.load(worktree / MOSAIC_DIR).limit("worker_timeout_minutes") or _DEFAULT_TIMEOUT_MINUTES
    except Exception:
        return _DEFAULT_TIMEOUT_MINUTES


# --- session start -------------------------------------------------------------


def session_start(payload: Dict[str, Any]) -> None:
    if payload.get("agent_id"):
        return
    cwd = Path(str(payload.get("cwd") or "."))
    if _find_run_dir(cwd) is None and not any((folder / MOSAIC_DIR).is_dir() for folder in (cwd, *cwd.parents)):
        return
    repo = Repo(cwd)
    branch = repo.git.current_branch() or ""
    if not branch.startswith(TRACK_BRANCH_PREFIX):
        return
    from . import ops

    track = repo.current_track()
    board = ops.status(repo, track)
    if board["closed_at"]:
        return
    counts = board["counts"]
    lines = [
        f"AgentsMosaic: this branch is the integration branch of track {board['track']} ({board['kind']}).",
        "Tasks: " + ", ".join(f"{counts[state]} {state}" for state in schema.STATES) + ".",
    ]
    if counts[schema.CLAIMED]:
        lines.append(
            "Some tasks are claimed, possibly left over from an earlier session. "
            "Run /mosaic:work to continue the track; it checks them first."
        )
    elif board["ready"]:
        lines.append("Run /mosaic:work to continue the track.")
    if counts[schema.AWAITING_INPUT]:
        lines.append("Tasks are awaiting input: /mosaic:answer walks through the questions.")
    _emit({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": "\n".join(lines)}})


# --- inside a worker -----------------------------------------------------------


def _worker_entry(payload: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """The task a subagent is working on, learned from the worktree paths it uses."""
    agent_id = payload.get("agent_id")
    if not agent_id:
        return None
    match = _WORKTREE.search(json.dumps(payload.get("tool_input") or {}))
    if match:
        main_root, task_id = Path(match.group(1)), match.group(2)
        run_dir = main_root / MOSAIC_DIR / RUN_DIR
        if not run_dir.is_dir():
            return None
        agents = _read_agents(run_dir)
        entry = agents.get(agent_id)
        if entry is None:
            entry = {"task": task_id, "worktree": str(run_dir / "worktrees" / task_id), "run_dir": str(run_dir)}
            agents[agent_id] = entry
            _write_agents(run_dir, agents)
        return entry
    run_dir = _find_run_dir(Path(str(payload.get("cwd") or ".")))
    if run_dir is None:
        return None
    return _read_agents(run_dir).get(agent_id)


def pre_tool_use(payload: Dict[str, Any]) -> None:
    entry = _worker_entry(payload)
    if entry is None:
        return
    worktree = Path(entry["worktree"])
    claimed = _claimed_file(worktree, entry["task"])
    if claimed is None:
        return
    claim = schema.last_claim(load(claimed)) or {}
    if not claim.get("at"):
        return
    limit = _timeout_minutes(worktree)
    if minutes_between(str(claim["at"]), now()) < limit:
        return
    run_dir = Path(entry["run_dir"])
    agents = _read_agents(run_dir)
    if payload["agent_id"] in agents:
        agents[payload["agent_id"]]["timed_out"] = True
        _write_agents(run_dir, agents)
    _emit(
        {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": (
                    f"The time limit for task {entry['task']} ({limit} minutes) has passed. "
                    "Stop working now. Do not run further commands. "
                    "Reply to the lead with the single word 'timeout' and one line on how far you got."
                ),
            }
        }
    )


def subagent_stop(payload: Dict[str, Any]) -> None:
    agent_id = payload.get("agent_id")
    if not agent_id or payload.get("stop_hook_active"):
        return
    run_dir = _find_run_dir(Path(str(payload.get("cwd") or ".")))
    if run_dir is None:
        return
    entry = _read_agents(run_dir).get(agent_id)
    if entry is None or entry.get("timed_out"):
        return
    worktree = Path(entry["worktree"])
    if not worktree.is_dir() or _claimed_file(worktree, entry["task"]) is None:
        return
    _emit(
        {
            "decision": "block",
            "reason": (
                f"Task {entry['task']} is still claimed. Before you finish, end it in its worktree with one of: "
                f"'agentsmosaic -C {worktree} done' (work complete), "
                f"'agentsmosaic -C {worktree} await' (a decision is needed; write it under '## Questions' first), "
                f"or 'agentsmosaic -C {worktree} drop --reason \"...\"' (it should not be done)."
            ),
        }
    )


_HANDLERS = {
    "session-start": session_start,
    "pre-tool-use": pre_tool_use,
    "subagent-stop": subagent_stop,
}


def run(event: str) -> int:
    """Entry point for ``agentsmosaic hook <event>``. Always exits 0."""
    handler = _HANDLERS.get(event)
    if handler is None:
        return 0
    try:
        raw = sys.stdin.read()
        payload = json.loads(raw) if raw.strip() else {}
        if isinstance(payload, dict):
            handler(payload)
    except Exception:
        pass
    return 0
