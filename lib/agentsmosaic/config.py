"""The plugin's configuration: built-in defaults, the project file, the local file."""

import copy
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import SCHEMA_VERSION
from .document import load_yaml_file
from .errors import MosaicError
from .schema import SCOPES

PROJECT_FILE = "config.yaml"
LOCAL_FILE = "config.local.yaml"

MODELS = ("haiku", "sonnet", "opus", "fable", "inherit")
EFFORTS = ("low", "medium", "high", "xhigh", "max")
CONFLICT_MODES = ("resolve", "stop")
FINISH_ACTIONS = ("open_pr",)

DEFAULTS: dict[str, Any] = {
    "schema": SCHEMA_VERSION,
    "specs": False,
    "profiles": {
        "focused": {"model": "sonnet", "effort": "medium"},
        "broad": {"model": "opus", "effort": "high"},
        "demanding": {"model": "fable", "effort": "high"},
    },
    "planner": {"model": "fable", "effort": "high"},
    "alternatives": {
        "focused": {"min": 2, "max": 2},
        "broad": {"min": 2, "max": 4},
        "limits": {"min": 1, "max": 4},
    },
    "allow_demanding": True,
    "on_conflict": "resolve",
    "worktree_setup": "",
    "when_finished": [],
    "limits": {
        "parallel_workers": 4,
        "check_after_minutes": 15,
        "worker_timeout_minutes": 45,
        "task_attempts": 2,
        "track_tokens": None,
        "pause_after_unfinished": 10,
        # How many times the tool tries the commit of one landing. A commit hook of the
        # repo may reject it; the lead fixes what the hook reports and continues, up to
        # this number, then backs out and hands the task to the developer.
        "landing_attempts": 2,
        # A sign that the track has a problem, not a pause to click through. A landing
        # should go through at once: a conflict is a rare race, and a rejected commit
        # means a worker handed over code the repo's hooks do not accept. This many
        # troubled landings in one track means the plan has overlapping tasks, or the
        # readiness checks miss what the hooks check. The board then says STOP, and it
        # stays until the developer re-plans, closes the track, or raises this number
        # on purpose.
        "stop_after_troubled_landings": 3,
    },
}


def _merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    merged = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _merge(merged[key], value)
        else:
            merged[key] = copy.deepcopy(value)
    return merged


def _unknown_keys(data: dict[str, Any], reference: dict[str, Any], prefix: str = "") -> list[str]:
    unknown: list[str] = []
    for key, value in data.items():
        if key not in reference:
            unknown.append(prefix + key)
        elif isinstance(value, dict) and isinstance(reference[key], dict):
            unknown += _unknown_keys(value, reference[key], prefix + key + ".")
    return unknown


@dataclass(frozen=True)
class Profile:
    name: str
    model: str
    effort: str


@dataclass(frozen=True)
class Config:
    data: dict[str, Any]

    # -- simple values -------------------------------------------------------

    @property
    def specs_dir(self) -> str | None:
        value = self.data.get("specs")
        return value if isinstance(value, str) and value.strip() else None

    @property
    def allow_demanding(self) -> bool:
        return bool(self.data["allow_demanding"])

    @property
    def on_conflict(self) -> str:
        return str(self.data["on_conflict"])

    @property
    def worktree_setup(self) -> str:
        return str(self.data.get("worktree_setup") or "").strip()

    @property
    def when_finished(self) -> list[str]:
        return list(self.data.get("when_finished") or [])

    def limit(self, name: str) -> int | None:
        value = self.data["limits"].get(name)
        return int(value) if value is not None else None

    # -- derived -------------------------------------------------------------

    def profile(self, name: str) -> Profile:
        entry = self.data["profiles"][name]
        return Profile(name=name, model=str(entry["model"]), effort=str(entry["effort"]))

    def planner_profile(self) -> Profile:
        entry = self.data["planner"]
        return Profile(name="planner", model=str(entry["model"]), effort=str(entry["effort"]))

    def alternatives_range(self, scope: str, track_range: dict[str, int] | None = None) -> tuple[int, int, bool]:
        """The (min, max) of alternatives for a task, and whether it was clamped.

        A track's recommendation wins over the scope default, inside the hard limits.
        """
        chosen = track_range if track_range else self.data["alternatives"][scope]
        limits = self.data["alternatives"]["limits"]
        low = max(int(limits["min"]), min(int(chosen["min"]), int(limits["max"])))
        high = max(low, min(int(chosen["max"]), int(limits["max"])))
        clamped = (low, high) != (int(chosen["min"]), int(chosen["max"]))
        return low, high, clamped


def validate(data: dict[str, Any]) -> list[str]:
    problems = [f"unknown setting '{key}'" for key in _unknown_keys(data, DEFAULTS)]
    if data.get("schema") != SCHEMA_VERSION:
        problems.append(f"'schema' must be {SCHEMA_VERSION}")
    specs = data.get("specs")
    if not (specs is None or specs is False or isinstance(specs, str)):
        problems.append("'specs' must be a directory in the repo, or false")
    for name in ("focused", "broad", "demanding"):
        entry = data.get("profiles", {}).get(name, {})
        if entry.get("model") not in MODELS:
            problems.append(f"profiles.{name}.model must be one of: {', '.join(MODELS)}")
        if entry.get("effort") not in EFFORTS:
            problems.append(f"profiles.{name}.effort must be one of: {', '.join(EFFORTS)}")
    planner = data.get("planner", {})
    if planner.get("model") not in MODELS or planner.get("effort") not in EFFORTS:
        problems.append("planner.model and planner.effort must be valid")
    for name in SCOPES + ("limits",):
        entry = data.get("alternatives", {}).get(name, {})
        low, high = entry.get("min"), entry.get("max")
        if not (isinstance(low, int) and isinstance(high, int) and 1 <= low <= high):
            problems.append(f"alternatives.{name} needs whole numbers min and max, with 1 <= min <= max")
    if not isinstance(data.get("allow_demanding"), bool):
        problems.append("'allow_demanding' must be true or false")
    if data.get("on_conflict") not in CONFLICT_MODES:
        problems.append(f"'on_conflict' must be one of: {', '.join(CONFLICT_MODES)}")
    if not isinstance(data.get("worktree_setup") or "", str):
        problems.append("'worktree_setup' must be a command, or empty")
    finished = data.get("when_finished") or []
    if not (isinstance(finished, list) and all(item in FINISH_ACTIONS for item in finished)):
        problems.append(f"'when_finished' may contain: {', '.join(FINISH_ACTIONS)}")
    limits = data.get("limits", {})
    for name in (
        "parallel_workers",
        "check_after_minutes",
        "worker_timeout_minutes",
        "task_attempts",
        "pause_after_unfinished",
        "landing_attempts",
        "stop_after_troubled_landings",
    ):
        value = limits.get(name)
        if not (isinstance(value, int) and not isinstance(value, bool) and value >= 1):
            problems.append(f"limits.{name} must be a whole number of 1 or more")
    tokens = limits.get("track_tokens")
    if tokens is not None and not (isinstance(tokens, int) and tokens >= 1):
        problems.append("limits.track_tokens must be a whole number, or null for no budget")
    return problems


def load(mosaic_dir: Path) -> Config:
    """Defaults, overridden by the project file, overridden by the local file."""
    data = copy.deepcopy(DEFAULTS)
    for name in (PROJECT_FILE, LOCAL_FILE):
        path = mosaic_dir / name
        if path.is_file():
            data = _merge(data, load_yaml_file(path))
    problems = validate(data)
    if problems:
        raise MosaicError("the configuration is not valid:\n  " + "\n  ".join(problems))
    return Config(data=data)


DEFAULT_FILE_TEXT = """\
# AgentsMosaic project configuration. Every setting is optional; what is left
# out uses the built-in default. Personal overrides (for example the models you
# want to use) go in config.local.yaml, which is not committed.
schema: 1

# A directory in the repo that holds behavior specs, or false to not use specs.
specs: false

# Run in every new worktree so a worker can run the project there, for example:
#   worktree_setup: "uv sync --offline"
# Leave empty to share the main checkout's environment.
worktree_setup: ""

# What the lead does on a merge conflict when landing a task: resolve or stop.
on_conflict: resolve
"""
