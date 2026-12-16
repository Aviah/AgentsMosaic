"""Shared fixtures: a throwaway git repo with AgentsMosaic set up, and a planned track."""

from __future__ import annotations

import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import List

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from agentsmosaic import ops, schema  # noqa: E402
from agentsmosaic.store import Repo, TaskRef, TrackRef  # noqa: E402


def git(cwd: Path, *args: str) -> str:
    result = subprocess.run(["git", *args], cwd=str(cwd), capture_output=True, text=True, check=True)
    return result.stdout.strip()


def fill(repo: Repo, task: TaskRef) -> None:
    """Give a new task the four sections a planner writes."""
    for name in schema.TASK_REQUIRED_SECTIONS:
        task.doc.set_section(name, f"{name} of {task.title}.")
    repo.save_task(task)


def record_decision(repo: Repo, task: TaskRef, count: int = 2) -> None:
    """What a worker writes before it may finish a task as done."""
    task.doc.set_section(
        schema.SEC_ALTERNATIVES,
        "\n\n".join(f"### a{n}: option {n}\nTrade-offs of option {n}." for n in range(1, count + 1)),
    )
    task.doc.meta["selected_alternative"] = "a1"
    task.doc.set_section(schema.SEC_RATIONALE, "It is the simplest.")
    task.doc.set_section(schema.SEC_RESULT, "Done as planned.")
    repo.save_task(task)


@pytest.fixture
def project(tmp_path: Path) -> Path:
    """A git repo with one commit."""
    root = tmp_path / "project"
    root.mkdir()
    git(root, "init", "--initial-branch=main")
    git(root, "config", "user.name", "Test")
    git(root, "config", "user.email", "test@example.invalid")
    git(root, "config", "commit.gpgsign", "false")
    (root / "app.py").write_text("def greet():\n    return 'hello'\n", encoding="utf-8")
    (root / "other.py").write_text("VALUE = 1\n", encoding="utf-8")
    git(root, "add", "--all")
    git(root, "commit", "-m", "initial")
    return root


@pytest.fixture
def repo(project: Path) -> Repo:
    return ops.init(project)


@dataclass
class Planned:
    repo: Repo
    track: TrackRef
    tasks: List[TaskRef]


@pytest.fixture
def planned(repo: Repo) -> Planned:
    """A change track with two independent tasks, planned and open for work."""
    track = ops.create_track(repo, "Greeting changes", schema.KIND_CHANGE)
    track.doc.set_section(schema.TSEC_INTENT, "Change the greeting.")
    track.doc.set_section(schema.TSEC_READY, "python -c 'import app'")
    repo.save_track(track)
    tasks = [
        ops.create_task(repo, "Change the greeting", "feature", "focused", "greeting", track=track),
        ops.create_task(repo, "Raise the value", "improvement", "focused", "values", track=track),
    ]
    for task in tasks:
        fill(repo, task)
    ops.plan_done(repo, track)
    ops.setup_done(repo, repo.find_track(track.full))
    return Planned(repo=repo, track=repo.find_track(track.full), tasks=[repo.find_task(t.id) for t in tasks])


def with_local_config(repo: Repo, text: str) -> Repo:
    """Write config.local.yaml and return a fresh Repo that reads it, as the next CLI call would."""
    (repo.mosaic / "config.local.yaml").write_text(text, encoding="utf-8")
    return Repo(repo.root)


def worker_repo(claim: dict) -> Repo:
    return Repo(Path(claim["worktree"]))
