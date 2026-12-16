"""Where things live in a host repo, and how task and track files are found.

Committed state is under ``.mosaic/`` in the working tree the command runs in:

    .mosaic/config.yaml
    .mosaic/backlog/ claimed/ awaiting_input/ done/ dropped/   one file per task
    .mosaic/tracks/<id>_<name>.md                              one file per track
    .mosaic/tracks/<id>_<name>.log.md                          the lead's log

Local, uncommitted state (worktrees, the fingerprint, check memory) is under
``.mosaic/run/`` in the main checkout, and is git-ignored.
"""

from dataclasses import dataclass
from pathlib import Path

from . import config as config_module
from .config import Config
from .document import Document, load, save
from .errors import MosaicError
from .gitops import Git
from .schema import STATES

MOSAIC_DIR = ".mosaic"
TRACKS_DIR = "tracks"
RUN_DIR = "run"
TRACK_BRANCH_PREFIX = "mosaic/"
TASK_BRANCH_PREFIX = "mosaic-task/"
# Where the work of an attempt that did not land is kept for the developer to look at.
KEPT_BRANCH_PREFIX = "mosaic-kept/"


@dataclass(frozen=True)
class TaskRef:
    id: str
    state: str
    path: Path
    doc: Document

    @property
    def title(self) -> str:
        return str(self.doc.meta.get("title", ""))

    @property
    def track(self) -> str:
        return str(self.doc.meta.get("track", ""))


@dataclass(frozen=True)
class TrackRef:
    full: str  # "<id>_<name>"
    path: Path
    doc: Document

    @property
    def id(self) -> str:
        return str(self.doc.meta.get("id", ""))

    @property
    def name(self) -> str:
        return str(self.doc.meta.get("name", ""))

    @property
    def branch(self) -> str:
        return str(self.doc.meta.get("branch", ""))

    @property
    def log_path(self) -> Path:
        return self.path.with_name(self.full + ".log.md")

    @property
    def pr_path(self) -> Path:
        return self.path.with_name(self.full + ".pr.md")


class Repo:
    """One working tree of a host repo, seen through the plugin's layout."""

    def __init__(self, cwd: Path) -> None:
        self.git = Git(cwd)
        self.root = self.git.toplevel()
        self.git = Git(self.root)
        common = self.git.common_dir()
        # The main checkout is the parent of the shared .git directory.
        self.main_root = common.parent if common.name == ".git" else self.root
        self._config: Config | None = None

    # -- paths ---------------------------------------------------------------

    @property
    def mosaic(self) -> Path:
        return self.root / MOSAIC_DIR

    @property
    def run_dir(self) -> Path:
        return self.main_root / MOSAIC_DIR / RUN_DIR

    @property
    def tracks_dir(self) -> Path:
        return self.mosaic / TRACKS_DIR

    def state_dir(self, state: str) -> Path:
        return self.mosaic / state

    def worktree_path(self, task_id: str) -> Path:
        return self.run_dir / "worktrees" / task_id

    def relative(self, path: Path) -> str:
        return str(path.relative_to(self.root))

    @staticmethod
    def task_branch(task_id: str) -> str:
        return TASK_BRANCH_PREFIX + task_id

    @staticmethod
    def kept_branch(task_id: str, attempt: int | str = "") -> str:
        """The branch that keeps one attempt's work; with no attempt, the prefix of all of a task's."""
        return f"{KEPT_BRANCH_PREFIX}{task_id}-{attempt}"

    @staticmethod
    def track_branch(full: str) -> str:
        return TRACK_BRANCH_PREFIX + full

    # -- setup ---------------------------------------------------------------

    def require_initialized(self) -> None:
        if not self.mosaic.is_dir():
            raise MosaicError(
                f"this repo has no {MOSAIC_DIR}/ folder. Run /mosaic:setup (or 'agentsmosaic init') first."
            )

    @property
    def config(self) -> Config:
        if self._config is None:
            self._config = config_module.load(self.mosaic)
        return self._config

    # -- tasks ---------------------------------------------------------------

    def tasks(self, state: str | None = None, track: str | None = None) -> list[TaskRef]:
        found: list[TaskRef] = []
        for name in STATES if state is None else (state,):
            folder = self.state_dir(name)
            if not folder.is_dir():
                continue
            for path in sorted(folder.glob("*.md")):
                doc = load(path)
                ref = TaskRef(id=str(doc.meta.get("id", path.stem)), state=name, path=path, doc=doc)
                if track is None or ref.track == track:
                    found.append(ref)
        return found

    def find_task(self, task_id: str) -> TaskRef:
        for name in STATES:
            folder = self.state_dir(name)
            if not folder.is_dir():
                continue
            for path in folder.glob(f"{task_id}_*.md"):
                return TaskRef(id=task_id, state=name, path=path, doc=load(path))
        raise MosaicError(f"no task with id '{task_id}' in this working tree")

    def task_states(self) -> dict:
        """Every task id mapped to the state folder it is in."""
        return {ref.id: ref.state for ref in self.tasks()}

    def save_task(self, ref: TaskRef) -> None:
        save(ref.path, ref.doc)

    # -- tracks --------------------------------------------------------------

    def tracks(self) -> list[TrackRef]:
        if not self.tracks_dir.is_dir():
            return []
        found: list[TrackRef] = []
        for path in sorted(self.tracks_dir.glob("*.md")):
            if path.name.endswith(".log.md") or path.name.endswith(".pr.md"):
                continue
            found.append(TrackRef(full=path.stem, path=path, doc=load(path)))
        return found

    def find_track(self, reference: str) -> TrackRef:
        """Find a track by id, by name, or by its full '<id>_<name>' form."""
        matches = [track for track in self.tracks() if reference in (track.full, track.id, track.name)]
        if not matches:
            raise MosaicError(f"no track matches '{reference}' in this working tree")
        if len(matches) > 1:
            names = ", ".join(track.full for track in matches)
            raise MosaicError(f"'{reference}' matches several tracks ({names}); use the id")
        return matches[0]

    def current_track(self) -> TrackRef:
        """The track this working tree belongs to, from its branch."""
        branch = self.git.current_branch() or ""
        if branch.startswith(TRACK_BRANCH_PREFIX):
            return self.find_track(branch[len(TRACK_BRANCH_PREFIX) :])
        if branch.startswith(TASK_BRANCH_PREFIX):
            task = self.find_task(branch[len(TASK_BRANCH_PREFIX) :])
            return self.find_track(task.track)
        raise MosaicError(
            f"the current branch '{branch}' does not belong to a track. Name the track, or switch to its branch."
        )

    def resolve_track(self, reference: str | None) -> TrackRef:
        return self.find_track(reference) if reference else self.current_track()

    def current_task(self) -> TaskRef:
        """The task of a worker's worktree, from its branch."""
        branch = self.git.current_branch() or ""
        if not branch.startswith(TASK_BRANCH_PREFIX):
            raise MosaicError(
                f"the current branch '{branch}' is not a task branch. "
                "Run this from the task's worktree (use -C <worktree>)."
            )
        return self.find_task(branch[len(TASK_BRANCH_PREFIX) :])

    def save_track(self, track: TrackRef) -> None:
        save(track.path, track.doc)


def split_full(full: str) -> tuple[str, str]:
    track_id, _, name = full.partition("_")
    return track_id, name
