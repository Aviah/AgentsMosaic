"""What a conflicted landing looks like, for the lead that has to resolve it.

A landing that stops on a conflict leaves a list of files. That is not enough to
resolve them: some conflicts put nothing in the file, and the lead has to know
which landed task the incoming one collides with and what each side intended.
This module reads that from git, so the lead needs no git commands of its own.
"""

import re
from dataclasses import asdict, dataclass
from typing import Any

from .errors import MosaicError
from .store import Repo

_LANDED_TASK = re.compile(r"\[task ([a-z0-9]+), \w+\]$")
_MAX_DIFF_LINES = 40
_BINARY_PROBE_BYTES = 8000  # git looks for a NUL byte in the start of a file

_BOTH, _OURS, _THEIRS = {2, 3}, {1, 2}, {1, 3}


@dataclass(frozen=True)
class ConflictedFile:
    path: str
    kind: str
    has_markers: bool
    landed_by: list[str]
    landed_change: str
    incoming_change: str

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def _is_binary(repo: Repo, path: str) -> bool:
    try:
        with (repo.root / path).open("rb") as file:
            return b"\0" in file.read(_BINARY_PROBE_BYTES)
    except OSError:
        return False


def _kind(repo: Repo, path: str, sides: set[int]) -> tuple[str, bool]:
    """A conflict in words, and whether git wrote conflict markers into the file."""
    if sides >= _BOTH:
        if _is_binary(repo, path):
            return "binary file, changed on both sides; the landed version is in place, with no markers", False
        return "changed on both sides; the conflict markers are in the file", True
    if sides == _THEIRS:
        return (
            "deleted on the integration branch, changed by the task; the task's version is in place, with no markers"
        ), False
    if sides == _OURS:
        return (
            "changed on the integration branch, deleted by the task; the landed version is in place, with no markers"
        ), False
    return "renamed, added or removed differently on the two sides; there are no markers", False


def _clip(lines: list[str]) -> list[str]:
    if len(lines) <= _MAX_DIFF_LINES:
        return lines
    return [*lines[:_MAX_DIFF_LINES], f"... {len(lines) - _MAX_DIFF_LINES} more line(s)"]


def _change(repo: Repo, base: str, tip: str, path: str) -> str:
    """What one side did to a file since the two sides parted."""
    before, after = repo.git.file_exists_at(base, path), repo.git.file_exists_at(tip, path)
    if not before and not after:
        return "did not have the file"
    if before and not after:
        return "deleted the file"
    lines = repo.git.diff_of_file(base, tip, path).splitlines()
    if not lines:
        return "did not change the file"
    verb = "changed" if before else "added"
    if any(line.startswith("Binary files ") for line in lines):
        return f"{verb} the file (binary, nothing to show)"
    start = next((index for index, line in enumerate(lines) if line.startswith("@@")), 0)
    return "\n".join([f"{verb} the file:", *_clip(lines[start:])])


def _landed_by(repo: Repo, base: str, path: str) -> list[str]:
    """The landings since the two sides parted that changed a file, newest first."""
    found: list[str] = []
    for subject in repo.git.subjects(base, "HEAD", path):
        match = _LANDED_TASK.search(subject)
        if match is None:
            found.append(f"a commit that is not a landing: {subject}")
            continue
        try:
            task = repo.find_task(match.group(1))
        except MosaicError:
            found.append(f"task {match.group(1)}")
        else:
            found.append(f"task {task.id} ({task.title}): {repo.relative(task.path)}")
    return found


def report(repo: Repo, task_id: str) -> list[ConflictedFile]:
    """Every file the landing in progress conflicts in. Run on the integration branch."""
    branch = repo.task_branch(task_id)
    base = repo.git.merge_base(branch)
    files: list[ConflictedFile] = []
    for path, sides in sorted(repo.git.unmerged_sides().items()):
        kind, has_markers = _kind(repo, path, sides)
        files.append(
            ConflictedFile(
                path=path,
                kind=kind,
                has_markers=has_markers,
                landed_by=_landed_by(repo, base, path),
                landed_change=_change(repo, base, "HEAD", path),
                incoming_change=_change(repo, base, branch, path),
            )
        )
    return files


def _indented(text: str, by: str) -> str:
    return "\n".join(by + line for line in text.splitlines())


def render(files: list[ConflictedFile]) -> str:
    """The report as text for the lead."""
    parts: list[str] = []
    for file in files:
        parts.append(f"{file.path}\n  {file.kind}")
        for landing in file.landed_by:
            parts.append(f"  collides with {landing}")
        parts.append("  the landed work " + _indented(file.landed_change, "    ").lstrip())
        parts.append("  the task " + _indented(file.incoming_change, "    ").lstrip())
    return "\n".join(parts)
