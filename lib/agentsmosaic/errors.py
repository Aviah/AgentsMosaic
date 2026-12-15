"""Error types. Each maps to a process exit code in the CLI."""

from __future__ import annotations

from typing import List


class MosaicError(Exception):
    """Something is wrong with the repo, the files or the call."""

    exit_code = 1


class Refused(MosaicError):
    """A rule of the workflow refuses the operation. Nothing was changed."""

    exit_code = 2


class MergeConflict(MosaicError):
    """Landing stopped on a merge conflict. The merge is left in progress."""

    exit_code = 3

    def __init__(self, message: str, files: List[str], next_step: str = "") -> None:
        super().__init__(message)
        self.files = files
        self.next_step = next_step


class ValidationFailed(MosaicError):
    """One or more files do not follow the format."""

    exit_code = 4

    def __init__(self, problems: List[str]) -> None:
        super().__init__("\n".join(problems))
        self.problems = problems
