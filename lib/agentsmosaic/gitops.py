"""A thin wrapper over the git command line.

Every state-changing git operation the plugin performs goes through this
module. It never pushes, pulls or fetches, and it never bypasses commit hooks.
"""

import subprocess
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from .errors import MosaicError


class GitError(MosaicError):
    def __init__(self, args: Sequence[str], returncode: int, output: str) -> None:
        super().__init__(f"git {' '.join(args)} failed ({returncode}):\n{output.strip()}")
        self.returncode = returncode
        self.output = output


@dataclass
class Git:
    """Git commands run in one working tree."""

    cwd: Path

    def run(self, *args: str, check: bool = True) -> str:
        try:
            result = subprocess.run(
                ["git", *args],
                cwd=str(self.cwd),
                capture_output=True,
                text=True,
            )
        except FileNotFoundError as exc:
            raise MosaicError("git is not installed or not on the PATH") from exc
        if check and result.returncode != 0:
            raise GitError(args, result.returncode, result.stdout + result.stderr)
        return result.stdout.strip()

    def ok(self, *args: str) -> bool:
        result = subprocess.run(["git", *args], cwd=str(self.cwd), capture_output=True, text=True)
        return result.returncode == 0

    # -- where we are --------------------------------------------------------

    def toplevel(self) -> Path:
        return Path(self.run("rev-parse", "--show-toplevel"))

    def common_dir(self) -> Path:
        path = Path(self.run("rev-parse", "--git-common-dir"))
        return path if path.is_absolute() else (self.cwd / path).resolve()

    def current_branch(self) -> str | None:
        name = self.run("symbolic-ref", "--quiet", "--short", "HEAD", check=False)
        return name or None

    def head(self, ref: str = "HEAD") -> str:
        return self.run("rev-parse", "--short=12", ref)

    def branch_exists(self, name: str) -> bool:
        return self.ok("show-ref", "--verify", "--quiet", f"refs/heads/{name}")

    def branches(self, prefix: str) -> list[str]:
        """Local branch names that start with a prefix."""
        # git's own pattern matches whole parts of a name only, so the prefix is applied here.
        output = self.run("for-each-ref", "--format=%(refname:short)", "refs/heads/")
        return [name for name in output.splitlines() if name.startswith(prefix)]

    def is_clean(self) -> bool:
        return not self.status_lines()

    def status_lines(self) -> list[str]:
        """Porcelain status, one 'XY path' line per file, untracked files listed singly."""
        result = subprocess.run(
            ["git", "status", "--porcelain", "--untracked-files=all"],
            cwd=str(self.cwd),
            capture_output=True,
            text=True,
        )
        if result.returncode != 0:
            raise GitError(["status"], result.returncode, result.stdout + result.stderr)
        return [line for line in result.stdout.splitlines() if line.strip()]

    def has_staged(self) -> bool:
        return not self.ok("diff", "--cached", "--quiet")

    def merge_in_progress(self) -> bool:
        return self.ok("rev-parse", "--verify", "--quiet", "MERGE_HEAD")

    def unmerged_files(self) -> list[str]:
        """Files with an unresolved conflict, by their exact names.

        ``-z`` matters: without it git quotes and escapes a name that has a
        non-ASCII character, a quote or a tab, and the result names no file.
        """
        output = self.run("diff", "--name-only", "--diff-filter=U", "-z")
        return [name for name in output.split("\0") if name]

    def unmerged_sides(self) -> dict[str, set[int]]:
        """For each conflicted file, the versions git holds: 1 the common start, 2 ours, 3 theirs.

        A side that is missing deleted the file, or never had it.
        """
        output = self.run("ls-files", "--unmerged", "-z")
        sides: dict[str, set[int]] = {}
        for entry in output.split("\0"):
            if entry:
                details, _, path = entry.partition("\t")
                sides.setdefault(path, set()).add(int(details.split()[2]))
        return sides

    # -- reading history -----------------------------------------------------

    def changed_files(self, base: str, tip: str, path: str | None = None) -> list[list[str]]:
        """Name-status lines for what ``tip`` changed since it left ``base``."""
        args = ["diff", "--name-status", "--find-renames", f"{base}...{tip}"]
        if path:
            args += ["--", path]
        output = self.run(*args)
        return [line.split("\t") for line in output.splitlines()] if output else []

    def file_exists_at(self, ref: str, path: str) -> bool:
        return self.ok("cat-file", "-e", f"{ref}:{path}")

    def list_files_at(self, ref: str, path: str) -> list[str]:
        output = self.run("ls-tree", "-r", "--name-only", ref, "--", path, check=False)
        return output.splitlines() if output else []

    def subjects(self, base: str, tip: str, path: str) -> list[str]:
        """The first lines of the commits after ``base`` up to ``tip`` that changed a file, newest first."""
        output = self.run("log", "--format=%s", f"{base}..{tip}", "--", path)
        return output.splitlines() if output else []

    def diff_of_file(self, base: str, tip: str, path: str) -> str:
        """How one file differs between two commits, as a plain diff."""
        # No external diff tool and no text conversion: both would run a command the repo configures.
        return self.run("diff", "--no-color", "--no-ext-diff", "--no-textconv", base, tip, "--", path)

    def commits_ahead(self, base: str, tip: str, excluding: str | None = None) -> int:
        """Commits in ``tip`` that ``base`` lacks; with ``excluding``, only those that change other paths."""
        args = ["rev-list", "--count", f"{base}..{tip}"]
        if excluding:
            args += ["--", ".", f":(exclude){excluding}"]
        return int(self.run(*args))

    # -- changing things -----------------------------------------------------

    def add(self, *paths: str) -> None:
        self.run("add", "--", *paths)

    def add_all(self) -> None:
        self.run("add", "--all")

    def move(self, source: str, target: str) -> None:
        self.run("mv", source, target)

    def commit(self, message: str) -> str:
        """Commit what is staged. The repo's commit hooks run as usual."""
        self.run("commit", "-m", message)
        return self.head()

    def snapshot(self, message: str) -> str:
        """Record the working tree as it is, committed or not, in a commit that is on no branch.

        This saves work, it does not land it, so like ``git stash`` it runs no
        hooks and moves no branch. With nothing uncommitted it is just HEAD.
        """
        self.run("add", "--all")
        tree = self.run("write-tree")
        if tree == self.run("rev-parse", "HEAD^{tree}"):
            return self.run("rev-parse", "HEAD")
        return self.run("commit-tree", tree, "-p", "HEAD", "-m", message)

    def create_branch(self, name: str, start: str = "HEAD") -> None:
        self.run("branch", name, start)

    def switch(self, name: str) -> None:
        self.run("switch", name)

    def delete_branch(self, name: str) -> None:
        self.run("branch", "-D", name)

    def worktree_add(self, path: Path, branch: str, start: str = "HEAD") -> None:
        self.run("worktree", "add", "-b", branch, str(path), start)

    def worktree_remove(self, path: Path) -> None:
        self.run("worktree", "remove", "--force", str(path))

    def worktree_prune(self) -> None:
        self.run("worktree", "prune")

    def merge_squash(self, branch: str) -> bool:
        """Stage a branch's combined change without committing. False means conflicts."""
        result = subprocess.run(
            ["git", "merge", "--squash", branch],
            cwd=str(self.cwd),
            capture_output=True,
            text=True,
        )
        if result.returncode == 0:
            return True
        if self.unmerged_files():
            return False
        raise GitError(["merge", "--squash", branch], result.returncode, result.stdout + result.stderr)

    def merge_base(self, other: str) -> str:
        return self.run("merge-base", "HEAD", other)

    def reset_hard(self, ref: str) -> None:
        """Move the current branch to a commit and drop everything else (ignored files stay)."""
        self.run("reset", "--hard", ref)
        self.run("clean", "-fd")

    def merge_abort(self) -> None:
        self.run("merge", "--abort")

    def discard_changes(self) -> None:
        """Throw away uncommitted changes and untracked files (ignored files stay)."""
        self.run("reset", "--hard", "HEAD")
        self.run("clean", "-fd")
