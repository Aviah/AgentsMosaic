"""A fingerprint of the parts of .git that can run code: hooks and config.

Recorded when a run starts and compared at landing and at the end, so that a
hook or a command-valued setting added during a run does not go unnoticed.
"""

import hashlib
import json
from pathlib import Path

from .store import Repo

FILE_NAME = "fingerprint.json"
# Settings git writes by itself when branches and worktrees are created.
_IGNORED_CONFIG_PREFIXES = ("branch.",)


def _hash_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _hooks(common_dir: Path) -> dict[str, str]:
    hooks_dir = common_dir / "hooks"
    found: dict[str, str] = {}
    if hooks_dir.is_dir():
        for path in sorted(hooks_dir.rglob("*")):
            if path.is_file() and not path.name.endswith(".sample"):
                found[str(path.relative_to(common_dir))] = _hash_file(path)
    return found


def _config(repo: Repo) -> dict[str, str]:
    output = repo.git.run("config", "--local", "--list", check=False)
    settings: dict[str, str] = {}
    for line in output.splitlines():
        key, _, value = line.partition("=")
        if not key.startswith(_IGNORED_CONFIG_PREFIXES):
            settings[key] = value
    common = repo.git.common_dir()
    for path in sorted(common.glob("worktrees/*/config.worktree")):
        settings["file:" + str(path.relative_to(common))] = _hash_file(path)
    return settings


def take(repo: Repo) -> dict[str, dict[str, str]]:
    return {"hooks": _hooks(repo.git.common_dir()), "config": _config(repo)}


def record(repo: Repo) -> None:
    repo.run_dir.mkdir(parents=True, exist_ok=True)
    (repo.run_dir / FILE_NAME).write_text(json.dumps(take(repo), indent=2, sort_keys=True), encoding="utf-8")


def recorded(repo: Repo) -> bool:
    return (repo.run_dir / FILE_NAME).is_file()


def differences(repo: Repo) -> list[str]:
    """What changed in hooks and config since the fingerprint was recorded."""
    path = repo.run_dir / FILE_NAME
    if not path.is_file():
        return []
    before = json.loads(path.read_text(encoding="utf-8"))
    after = take(repo)
    changes: list[str] = []
    for group, label in (("hooks", "git hook"), ("config", "git config")):
        old, new = before.get(group, {}), after.get(group, {})
        for key in sorted(set(old) | set(new)):
            if key not in old:
                changes.append(f"{label} added: {key}")
            elif key not in new:
                changes.append(f"{label} removed: {key}")
            elif old[key] != new[key]:
                changes.append(f"{label} changed: {key}")
    return changes
