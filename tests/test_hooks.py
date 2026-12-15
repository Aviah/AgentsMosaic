"""The Claude Code hooks, fed with sample payloads."""

from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Any, Dict

import pytest

from agentsmosaic import hooks, ops
from agentsmosaic.util import now_iso

from conftest import Planned


def call(handler: Any, payload: Dict[str, Any], capsys: pytest.CaptureFixture) -> Dict[str, Any]:
    handler(payload)
    out = capsys.readouterr().out
    return json.loads(out) if out.strip() else {}


def worker_payload(claim: dict, agent: str = "agent-1") -> Dict[str, Any]:
    return {
        "agent_id": agent,
        "cwd": str(Path(claim["worktree"]).parents[3]),
        "tool_name": "Bash",
        "tool_input": {"command": f"agentsmosaic -C {claim['worktree']} show {claim['task']}"},
    }


def test_hooks_are_silent_outside_a_mosaic_repo(tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    payload = {"cwd": str(tmp_path), "agent_id": "a", "tool_input": {"command": "ls"}}
    assert call(hooks.session_start, {"cwd": str(tmp_path)}, capsys) == {}
    assert call(hooks.pre_tool_use, payload, capsys) == {}
    assert call(hooks.subagent_stop, payload, capsys) == {}


def test_session_start_describes_the_track(planned: Planned, capsys: pytest.CaptureFixture) -> None:
    output = call(hooks.session_start, {"cwd": str(planned.repo.root)}, capsys)
    context = output["hookSpecificOutput"]["additionalContext"]
    assert planned.track.full in context and "/mosaic:work" in context


def test_session_start_is_silent_in_a_subagent(planned: Planned, capsys: pytest.CaptureFixture) -> None:
    assert call(hooks.session_start, {"cwd": str(planned.repo.root), "agent_id": "a"}, capsys) == {}


def test_tool_use_is_allowed_within_the_time_limit(planned: Planned, capsys: pytest.CaptureFixture) -> None:
    claim = ops.claim(planned.repo, planned.tasks[0].id)
    assert call(hooks.pre_tool_use, worker_payload(claim), capsys) == {}


def test_tool_use_is_denied_after_the_time_limit(
    planned: Planned, capsys: pytest.CaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    claim = ops.claim(planned.repo, planned.tasks[0].id)
    payload = worker_payload(claim)
    assert call(hooks.pre_tool_use, payload, capsys) == {}
    year = int(now_iso()[:4]) + 1
    monkeypatch.setenv("AGENTSMOSAIC_NOW", f"{year}-01-01T00:00:00Z")
    output = call(hooks.pre_tool_use, payload, capsys)
    assert output["hookSpecificOutput"]["permissionDecision"] == "deny"
    # a later call that names no worktree path is still recognized by its agent id
    later = dict(payload, tool_input={"command": "ls"})
    assert call(hooks.pre_tool_use, later, capsys)["hookSpecificOutput"]["permissionDecision"] == "deny"
    # and a timed-out worker is allowed to stop
    assert call(hooks.subagent_stop, payload, capsys) == {}


def test_a_worker_cannot_stop_while_its_task_is_claimed(planned: Planned, capsys: pytest.CaptureFixture) -> None:
    claim = ops.claim(planned.repo, planned.tasks[0].id)
    payload = worker_payload(claim)
    call(hooks.pre_tool_use, payload, capsys)
    output = call(hooks.subagent_stop, payload, capsys)
    assert output["decision"] == "block" and "done" in output["reason"]
    assert call(hooks.subagent_stop, dict(payload, stop_hook_active=True), capsys) == {}


def test_a_worker_may_stop_after_finishing(planned: Planned, capsys: pytest.CaptureFixture) -> None:
    claim = ops.claim(planned.repo, planned.tasks[0].id)
    payload = worker_payload(claim)
    call(hooks.pre_tool_use, payload, capsys)
    ops.finish_drop(ops.Repo(Path(claim["worktree"])), "not needed")
    assert call(hooks.subagent_stop, payload, capsys) == {}


def test_other_subagents_are_left_alone(planned: Planned, capsys: pytest.CaptureFixture) -> None:
    payload = {"agent_id": "reviewer-1", "cwd": str(planned.repo.root), "tool_input": {"command": "git log"}}
    assert call(hooks.pre_tool_use, payload, capsys) == {}
    assert call(hooks.subagent_stop, payload, capsys) == {}


def test_run_never_fails(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture) -> None:
    monkeypatch.setattr("sys.stdin", io.StringIO("not json"))
    assert hooks.run("pre-tool-use") == 0
    monkeypatch.setattr("sys.stdin", io.StringIO("{}"))
    assert hooks.run("no-such-event") == 0
    assert capsys.readouterr().out == ""
