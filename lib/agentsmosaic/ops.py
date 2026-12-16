"""The operations of the workflow. Each one checks its rules, then changes files and git.

Who runs what:

- the planner: ``create_task``, ``plan_done``
- the lead, on the track's integration branch: ``setup_done``, ``claim``, ``land``,
  ``unclaim``, ``answer``, ``lead_drop``, ``add_log``, ``close_track``
- a worker, in its task's worktree: ``finish_done``, ``finish_await``, ``finish_drop``,
  ``create_task`` (for discovered work)
"""

import hashlib
import json
import re
import shlex
import subprocess
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from . import SCHEMA_VERSION, conflicts, fingerprint, schema
from .config import DEFAULT_FILE_TEXT, LOCAL_FILE, PROJECT_FILE
from .document import Document, save
from .errors import CommitRejected, MergeConflict, MosaicError, Refused, ValidationFailed
from .gitops import Git, GitError
from .store import MOSAIC_DIR, RUN_DIR, Repo, TaskRef, TrackRef
from .util import minutes_between, new_id, now, now_iso, slugify

_TOKENS = re.compile(r"\btokens=(\d+)\b")
_NOTE = "note: "  # starts every entry the lead wrote itself
_NOTE_ENTRY = re.compile(rf"^- `[^`]+` {_NOTE}")
# A log entry the tool wrote for a landing that did not go through at once: it landed after
# trouble, or it was backed out. The group is the trouble. A note the lead wrote does not match.
_TROUBLED_LANDING = re.compile(
    r"^- `[^`]+` (?:land `[a-z0-9]+` as \w+|back out the landing of `[a-z0-9]+`) after ([^:]+):", re.MULTILINE
)
_LANDING_MARKER = "landing"


# --- small shared pieces ------------------------------------------------------


def _history_entry(state: str, **extra: Any) -> dict[str, Any]:
    entry: dict[str, Any] = {"state": state, "at": now_iso()}
    entry.update({key: value for key, value in extra.items() if value is not None})
    return entry


def _log(track: TrackRef, text: str) -> None:
    """Append one line to the lead's log. The caller's commit carries it."""
    path = track.log_path
    if not path.exists():
        path.write_text(f"# Lead log: {track.full}\n\n", encoding="utf-8")
    with path.open("a", encoding="utf-8") as handle:
        handle.write(f"- `{now_iso()}` {text}\n")


def _require_track_branch(repo: Repo, track: TrackRef) -> None:
    branch = repo.git.current_branch()
    if branch != track.branch:
        raise Refused(
            f"this must run on the track's integration branch '{track.branch}', but the current branch is '{branch}'"
        )


def _require_clean(repo: Repo) -> None:
    if not repo.git.is_clean():
        raise Refused("the working tree has uncommitted changes; commit or discard them first")


def _move_task(repo: Repo, task: TaskRef, state: str, entry: dict[str, Any]) -> TaskRef:
    """Move a task file to another state folder and stamp its history. Staged, not committed."""
    if state not in schema.TRANSITIONS[task.state]:
        raise Refused(f"a task cannot go from '{task.state}' to '{state}'")
    target = repo.state_dir(state) / task.path.name
    target.parent.mkdir(parents=True, exist_ok=True)
    task.doc.meta.setdefault("history", []).append(entry)
    repo.git.move(repo.relative(task.path), repo.relative(target))
    save(target, task.doc)
    repo.git.add(repo.relative(target))
    return TaskRef(id=task.id, state=state, path=target, doc=task.doc)


@dataclass(frozen=True)
class Execution:
    """How a task is to be run: the profile and the alternatives range."""

    profile: str
    model: str
    effort: str
    alt_min: int
    alt_max: int
    clamped: bool
    demanding_ignored: bool

    def as_dict(self) -> dict[str, Any]:
        return dict(self.__dict__)


def execution_for(repo: Repo, task: TaskRef, track: TrackRef) -> Execution:
    config = repo.config
    scope = str(task.doc.meta.get("scope", "focused"))
    demanding = track.doc.meta.get("demanding", [])
    marked = demanding == schema.DEMANDING_ALL or (isinstance(demanding, list) and task.id in demanding)
    name = "demanding" if (marked and config.allow_demanding) else scope
    profile = config.profile(name)
    low, high, clamped = config.alternatives_range(scope, track.doc.meta.get("alternatives"))
    return Execution(
        profile=name,
        model=profile.model,
        effort=profile.effort,
        alt_min=low,
        alt_max=high,
        clamped=clamped,
        demanding_ignored=marked and not config.allow_demanding,
    )


# --- setup ---------------------------------------------------------------------


def init(cwd: Path, commit: bool = True) -> Repo:
    """Create ``.mosaic/`` in a repo: the state folders, the config, the ignore file."""
    repo = Repo(cwd)
    mosaic = repo.mosaic
    for state in schema.STATES:
        folder = mosaic / state
        folder.mkdir(parents=True, exist_ok=True)
        (folder / ".gitkeep").touch()
    (mosaic / "tracks").mkdir(exist_ok=True)
    (mosaic / "tracks" / ".gitkeep").touch()
    config_path = mosaic / PROJECT_FILE
    if not config_path.exists():
        config_path.write_text(DEFAULT_FILE_TEXT, encoding="utf-8")
    ignore = mosaic / ".gitignore"
    if not ignore.exists():
        ignore.write_text(f"{RUN_DIR}/\n{LOCAL_FILE}\n", encoding="utf-8")
    fingerprint.record(repo)
    if commit:
        repo.git.add(MOSAIC_DIR)
        if repo.git.has_staged():
            repo.git.commit("mosaic: set up .mosaic/")
    return repo


# --- tracks --------------------------------------------------------------------


def create_track(repo: Repo, name: str, kind: str, specs_commit: str | None = None) -> TrackRef:
    """Start a track: its integration branch from the current commit, and its file."""
    repo.require_initialized()
    _require_clean(repo)
    if kind not in schema.KINDS:
        raise MosaicError(f"kind must be one of: {', '.join(schema.KINDS)}")
    slug = slugify(name)
    track_id = "t" + new_id(3)
    full = f"{track_id}_{slug}"
    branch = repo.track_branch(full)
    baseline = repo.git.head()
    repo.git.create_branch(branch)
    repo.git.switch(branch)

    sections = {
        section: ""
        for section in schema.TRACK_SECTIONS
        if kind == schema.KIND_REFACTOR or section not in schema.TRACK_REFACTOR_SECTIONS
    }
    doc = Document(
        meta={
            "schema": SCHEMA_VERSION,
            "id": track_id,
            "name": slug,
            "kind": kind,
            "branch": branch,
            "baseline_commit": baseline,
            "specs_commit": specs_commit,
            "demanding": [],
            "alternatives": None,
            "first": [],
            "setup_done": False,
            "created_at": now_iso(),
            "closed_at": None,
        },
        sections=sections,
    )
    track = TrackRef(full=full, path=repo.tracks_dir / f"{full}.md", doc=doc)
    repo.save_track(track)
    _log(track, f"track started on branch `{branch}`, baseline `{baseline}`")
    fingerprint.record(repo)
    repo.git.add(repo.relative(repo.tracks_dir))
    repo.git.commit(f"mosaic: start track {full}")
    return track


def track_branches(repo: Repo) -> list[str]:
    """The '<id>_<name>' of every track that has an integration branch in this repo."""
    prefix = repo.track_branch("")
    return [name[len(prefix) :] for name in repo.git.branches(prefix)]


def switch_to_track(repo: Repo, reference: str) -> str:
    """Switch the working tree to a track's integration branch, found by id, name or full form."""
    matches = [
        full for full in track_branches(repo) if reference in (full, full.partition("_")[0], full.partition("_")[2])
    ]
    if not matches:
        raise MosaicError(f"no track branch matches '{reference}'")
    if len(matches) > 1:
        raise MosaicError(f"'{reference}' matches several tracks ({', '.join(matches)}); use the id")
    _require_clean(repo)
    repo.git.switch(repo.track_branch(matches[0]))
    return matches[0]


def _check_plan(repo: Repo, track: TrackRef) -> list[str]:
    """Problems in a track's plan: file format, references, dependency cycles."""
    problems = [f"{track.path.name}: {problem}" for problem in schema.validate_track(track.doc)]
    if not track.doc.section(schema.TSEC_READY):
        problems.append(
            f"{track.path.name}: '## Readiness checks' is empty: list the commands every worker runs before finishing"
        )
    tasks = repo.tasks(track=track.full)
    known = repo.task_states()
    for task in tasks:
        problems += [f"{task.path.name}: {p}" for p in schema.validate_task(task.doc, task.state)]
        for dependency in task.doc.meta.get("depends_on") or []:
            if dependency not in known:
                problems.append(f"{task.path.name}: depends on unknown task '{dependency}'")
    track_ids = {task.id for task in tasks}
    for task_id in track.doc.meta.get("first") or []:
        if task_id not in track_ids:
            problems.append(f"{track.path.name}: 'first' names '{task_id}', which is not a task of this track")
    demanding = track.doc.meta.get("demanding")
    if isinstance(demanding, list):
        for task_id in demanding:
            if task_id not in track_ids:
                problems.append(f"{track.path.name}: 'demanding' names '{task_id}', which is not a task of this track")

    graph = {task.id: list(task.doc.meta.get("depends_on") or []) for task in tasks}
    visiting: set = set()
    finished: set = set()

    def visit(node: str, trail: list[str]) -> None:
        if node in finished or node not in graph:
            return
        if node in visiting:
            problems.append("dependency cycle: " + " -> ".join(trail + [node]))
            return
        visiting.add(node)
        for dependency in graph[node]:
            visit(dependency, trail + [node])
        visiting.discard(node)
        finished.add(node)

    for node in graph:
        visit(node, [])
    return problems


def plan_done(repo: Repo, track: TrackRef) -> dict[str, Any]:
    """Validate a track's plan and commit it."""
    _require_track_branch(repo, track)
    problems = _check_plan(repo, track)
    if problems:
        raise ValidationFailed(problems)
    tasks = repo.tasks(track=track.full)
    if not tasks:
        raise Refused("the track has no tasks yet")
    notices: list[str] = []
    for task in tasks:
        execution = execution_for(repo, task, track)
        if execution.clamped:
            notices.append(
                f"{task.id}: the alternatives range is clamped to {execution.alt_min}-{execution.alt_max} "
                "by the configured limits"
            )
        if execution.demanding_ignored:
            notices.append(f"{task.id}: marked demanding, but the configuration does not allow it")
    _log(track, f"plan recorded: {len(tasks)} task(s)")
    repo.git.add(MOSAIC_DIR)
    repo.git.commit(f"mosaic: plan {track.full}")
    return {"tasks": len(tasks), "notices": sorted(set(notices))}


def setup_done(repo: Repo, track: TrackRef) -> None:
    """Commit the lead's setup step (project docs, new libraries) and open the track for work."""
    _require_track_branch(repo, track)
    track.doc.meta["setup_done"] = True
    repo.save_track(track)
    _log(track, "setup step done")
    repo.git.add_all()
    repo.git.commit(f"mosaic: track setup for {track.full}")


def add_log(repo: Repo, track: TrackRef, text: str) -> None:
    """A written entry by the lead, for a judgment call.

    It is marked as a note and kept on one line, so that whatever the lead writes
    cannot be taken for an entry of the tool, which the board counts.
    """
    _require_track_branch(repo, track)
    _log(track, _NOTE + " ".join(text.split()))
    repo.git.add(repo.relative(track.log_path))
    repo.git.commit(f"mosaic: log ({track.full})")


# --- tasks: creation -------------------------------------------------------------


def _task_id_taken(repo: Repo, task_id: str) -> bool:
    return any(next(repo.state_dir(state).glob(f"{task_id}_*.md"), None) is not None for state in schema.STATES)


def create_task(
    repo: Repo,
    title: str,
    task_type: str,
    scope: str,
    area: str,
    track: TrackRef | None = None,
    depends_on: Sequence[str] = (),
    priority: str = "normal",
    discovered_during: str | None = None,
    rules: Sequence[str] = (),
) -> TaskRef:
    """Write a new task file into backlog. Not committed: it rides with the caller's commit."""
    repo.require_initialized()
    track = track or repo.current_track()
    task_id = new_id(8)
    while _task_id_taken(repo, task_id):
        task_id = new_id(8)
    doc = Document(
        meta={
            "schema": SCHEMA_VERSION,
            "id": task_id,
            "title": title.strip(),
            "type": task_type,
            "scope": scope,
            "area": area,
            "track": track.full,
            "priority": priority,
            "depends_on": list(depends_on),
            "discovered_during": discovered_during,
            "rules": list(rules),
            "selected_alternative": None,
            "history": [_history_entry(schema.BACKLOG)],
        },
        sections={name: "" for name in schema.TASK_SECTIONS},
    )
    problems = [p for p in schema.validate_task(doc) if "is empty" not in p]
    if problems:
        raise ValidationFailed(problems)
    path = repo.state_dir(schema.BACKLOG) / schema.task_filename(task_id, title)
    save(path, doc)
    return TaskRef(id=task_id, state=schema.BACKLOG, path=path, doc=doc)


# --- the lead: selecting and claiming -------------------------------------------


@dataclass(frozen=True)
class ReadyTask:
    task: TaskRef
    ready: bool
    reasons: list[str]


def survey(repo: Repo, track: TrackRef) -> list[ReadyTask]:
    """Every backlog task of a track, with whether it can be claimed now and why not."""
    states = repo.task_states()
    tasks = repo.tasks(track=track.full)
    claimed = [task for task in tasks if task.state == schema.CLAIMED]
    claimed_areas = {str(task.doc.meta.get("area")) for task in claimed}
    first = [task_id for task_id in (track.doc.meta.get("first") or []) if states.get(task_id) != schema.DONE]
    attempts_limit = repo.config.limit("task_attempts") or 1
    parallel_limit = repo.config.limit("parallel_workers") or 1

    result: list[ReadyTask] = []
    for task in tasks:
        if task.state != schema.BACKLOG:
            continue
        reasons: list[str] = []
        if not track.doc.meta.get("setup_done"):
            reasons.append("the track's setup step is not done")
        waiting = [d for d in (task.doc.meta.get("depends_on") or []) if states.get(d) != schema.DONE]
        if waiting:
            reasons.append("depends on unfinished: " + ", ".join(waiting))
        if first:
            if task.id != first[0]:
                reasons.append(f"the track's 'first' tasks are not done (next: {first[0]})")
            elif claimed:
                reasons.append("'first' tasks run one at a time, and a task is still claimed")
        if str(task.doc.meta.get("area")) in claimed_areas:
            reasons.append(f"a claimed task is working in the same area ({task.doc.meta.get('area')})")
        if schema.claim_count(task.doc) >= attempts_limit:
            reasons.append(f"already attempted {attempts_limit} time(s)")
        if len(claimed) >= parallel_limit:
            reasons.append(f"{parallel_limit} worker(s) already running")
        result.append(ReadyTask(task=task, ready=not reasons, reasons=reasons))
    priority_order = {"high": 0, "normal": 1, "low": 2}
    result.sort(key=lambda item: (not item.ready, priority_order.get(str(item.task.doc.meta.get("priority")), 1)))
    return result


def claim(repo: Repo, task_id: str, by: str | None = None, allow_overlap: bool = False) -> dict[str, Any]:
    """Claim a task for a worker: commit the claim, then create its worktree."""
    repo.require_initialized()
    task = repo.find_task(task_id)
    track = repo.find_track(task.track)
    _require_track_branch(repo, track)
    _require_clean(repo)
    if task.state != schema.BACKLOG:
        raise Refused(f"task {task_id} is in '{task.state}', not in backlog")
    entry = next((item for item in survey(repo, track) if item.task.id == task_id), None)
    reasons = list(entry.reasons) if entry else []
    if allow_overlap:
        reasons = [reason for reason in reasons if "same area" not in reason]
    if reasons:
        raise Refused(f"task {task_id} cannot be claimed now:\n  " + "\n  ".join(reasons))

    worker = by or f"worker-{task_id}"
    branch = repo.task_branch(task_id)
    execution = execution_for(repo, task, track)
    base = repo.git.head()
    task = _move_task(
        repo,
        task,
        schema.CLAIMED,
        _history_entry(schema.CLAIMED, by=worker, branch=branch, base_commit=base, profile=execution.profile),
    )
    _log(track, f"claim `{task_id}` for {worker} ({execution.profile}): {task.title}")
    repo.git.add(repo.relative(track.log_path))
    repo.git.commit(f"mosaic: claim {task_id}: {task.title}")

    worktree = repo.worktree_path(task_id)
    _discard_worktree(repo, task_id)
    worktree.parent.mkdir(parents=True, exist_ok=True)
    repo.git.worktree_add(worktree, branch)
    setup_error = _run_worktree_setup(repo, worktree)
    return {
        "task": task_id,
        "title": task.title,
        "worker": worker,
        "worktree": str(worktree),
        "branch": branch,
        "execution": execution.as_dict(),
        "setup_error": setup_error,
    }


def _run_worktree_setup(repo: Repo, worktree: Path) -> str | None:
    command = repo.config.worktree_setup
    if not command:
        return None
    result = subprocess.run(command, shell=True, cwd=str(worktree), capture_output=True, text=True)
    if result.returncode != 0:
        return f"'{command}' failed ({result.returncode}): {(result.stdout + result.stderr).strip()[-2000:]}"
    return None


def _discard_worktree(repo: Repo, task_id: str) -> None:
    """Remove a task's worktree and branch, if they exist. Safe to repeat."""
    main = Git(repo.main_root)
    worktree = repo.worktree_path(task_id)
    if worktree.exists():
        try:
            main.worktree_remove(worktree)
        except MosaicError:
            pass
    try:
        main.worktree_prune()
    except MosaicError:
        pass
    branch = repo.task_branch(task_id)
    if main.branch_exists(branch):
        try:
            main.delete_branch(branch)
        except MosaicError:
            pass


def _keep_work(repo: Repo, task_id: str, track: TrackRef, attempt: int) -> str | None:
    """Put what a worker made, committed or not, on a branch of its own, before the worktree goes.

    Work is deleted only once it has landed. An attempt that ends any other way
    may still hold something worth reading or copying, so it stays on a "kept"
    branch until the task lands or is dropped. Returns the branch, or None when
    the worker made nothing.
    """
    main = Git(repo.main_root)
    worktree = repo.worktree_path(task_id)
    branch = repo.task_branch(task_id)
    if not main.branch_exists(branch):
        return None
    tip = branch
    inside = Git(worktree)
    # A folder that is not the task's checkout would make git act on the repo around it.
    if worktree.is_dir() and inside.ok("rev-parse", "--git-dir") and inside.current_branch() == branch:
        if inside.toplevel().resolve() == worktree.resolve():
            try:
                tip = inside.snapshot(f"unfinished work of task {task_id}, attempt {attempt}")
            except GitError:
                pass  # what the worker committed is still on its branch
    if not main.commits_ahead(track.branch, tip):
        return None
    kept = repo.kept_branch(task_id, attempt)
    if main.branch_exists(kept):
        main.delete_branch(kept)
    main.create_branch(kept, tip)
    return kept


def _drop_kept_work(repo: Repo, task_id: str) -> None:
    """Delete the kept branches of a task that has landed or was dropped."""
    main = Git(repo.main_root)
    for kept in main.branches(repo.kept_branch(task_id)):
        try:
            main.delete_branch(kept)
        except MosaicError:
            pass


# --- the worker: reading the task and finishing -----------------------------------


def brief(repo: Repo, task_id: str, plugin_root: Path | None = None) -> str:
    """Everything a worker needs for one task: the task, its track's guidance, its limits."""
    task = repo.find_task(task_id)
    track = repo.find_track(task.track)
    execution = execution_for(repo, task, track)
    kind = str(track.doc.meta.get("kind"))
    parts: list[str] = [
        f"# Task {task.id}: {task.title}",
        "",
        f"- File: `{repo.relative(task.path)}`",
        f"- Track: {track.full} ({kind})",
        f"- Scope: {task.doc.meta.get('scope')}, type: {task.doc.meta.get('type')}, area: {task.doc.meta.get('area')}",
        f"- Alternatives to record: {execution.alt_min}"
        + (f" to {execution.alt_max}" if execution.alt_max != execution.alt_min else ""),
    ]
    rules = task.doc.meta.get("rules") or []
    if rules:
        parts.append(f"- Spec rules this task implements: {', '.join(rules)}")
    if track.doc.meta.get("specs_commit"):
        parts.append(f"- Specs are pinned at commit `{track.doc.meta['specs_commit']}`; do not edit them")
    parts.append("")
    for name in schema.TASK_SECTIONS:
        text = task.doc.section(name)
        if text:
            parts += [f"## {name}", "", text, ""]
    guidance = [(name, track.doc.section(name)) for name in schema.TRACK_WORKER_SECTIONS]
    guidance = [(name, text) for name, text in guidance if text]
    if guidance:
        parts += ["# Track guidance (applies to every task of this track)", ""]
        for name, text in guidance:
            parts += [f"## {name}", "", text, ""]
    if kind == schema.KIND_REFACTOR and plugin_root is not None:
        grounding = plugin_root / "reference" / "worker-refactor.md"
        if grounding.is_file():
            parts += [grounding.read_text(encoding="utf-8").strip(), ""]
    parts += [
        "# Before you finish",
        "",
        "Your work is ready when all of this holds, in this order:",
        "",
        "1. Your changes are committed on this worktree's branch (`git add`, `git commit`).",
        f"2. The branch is up to date: `git merge {track.branch}`. If it conflicts, what has landed stays as it "
        "is and your change is applied on top of it.",
        "3. The readiness checks below pass on the result. Run them again after every merge.",
        "4. `agentsmosaic done` accepts the task. It refuses a branch that is behind.",
        "",
        "## Readiness checks",
        "",
        track.doc.section(schema.TSEC_READY) or "None listed. Run the project's tests and checks for what you touched.",
        "",
    ]
    return "\n".join(parts).rstrip() + "\n"


def _worker_task(repo: Repo) -> TaskRef:
    task = repo.current_task()
    if task.state != schema.CLAIMED:
        raise Refused(f"task {task.id} is in '{task.state}' here; it has already been finished")
    return task


def _foreign_mosaic_changes(repo: Repo, task: TaskRef) -> list[str]:
    """Changes under .mosaic/ that a worker is not allowed to make."""
    own = repo.relative(task.path)
    backlog = f"{MOSAIC_DIR}/{schema.BACKLOG}/"
    foreign: list[str] = []
    for line in repo.git.status_lines():
        status, path = line[:2], line[3:].strip().strip('"')
        if " -> " in path:
            path = path.split(" -> ", 1)[1]
        if not path.startswith(MOSAIC_DIR + "/"):
            continue
        if path == own:
            continue
        if path.startswith(backlog) and status.strip() in ("??", "A"):
            continue
        foreign.append(path)
    return foreign


def _require_only_own_mosaic_changes(repo: Repo, task: TaskRef) -> None:
    foreign = _foreign_mosaic_changes(repo, task)
    if foreign:
        raise Refused(
            "a worker may change only its own task file and add new backlog tasks, but these were changed:\n  "
            + "\n  ".join(foreign)
        )


def _require_no_merge(repo: Repo) -> None:
    if repo.git.merge_in_progress():
        raise Refused("a merge is in progress in this worktree; resolve and commit it, or run 'git merge --abort'")


def finish_done(repo: Repo) -> TaskRef:
    """A worker finishes its task: the gate, then a commit with the task file and anything uncommitted.

    The worker commits its own work and brings the branch up to date with git;
    this only checks that it did. Landing combines the branch into one commit.
    """
    task = _worker_task(repo)
    track = repo.find_track(task.track)
    _require_no_merge(repo)
    execution = execution_for(repo, task, track)
    problems = schema.done_gate(task.doc, execution.alt_min, execution.alt_max)
    problems += [p for p in schema.validate_task(task.doc, task.state)]
    if problems:
        raise Refused(f"task {task.id} cannot be finished yet:\n  " + "\n  ".join(problems))
    _require_only_own_mosaic_changes(repo, task)
    _check_branch_mosaic_changes(repo, task.id, track.branch, "HEAD")
    # Only landed work counts: the lead's bookkeeping commits change nothing but .mosaic/.
    behind = repo.git.commits_ahead("HEAD", track.branch, excluding=MOSAIC_DIR)
    if behind:
        raise Refused(
            f"this branch is {behind} landed commit(s) behind the integration branch. Commit your work, run "
            f"'git merge {track.branch}', re-run the readiness checks on the result, then run done again."
        )
    task = _move_task(repo, task, schema.DONE, _history_entry(schema.DONE))
    repo.git.add_all()
    repo.git.commit(f"{task.title} [task {task.id}]")
    return task


def _finish_without_code(repo: Repo, state: str, note: str | None) -> TaskRef:
    """End a task as awaiting input or dropped: only task files land, code is discarded."""
    task = _worker_task(repo)
    _require_only_own_mosaic_changes(repo, task)
    track = repo.find_track(task.track)
    if repo.git.merge_in_progress():
        repo.git.merge_abort()
    _check_branch_mosaic_changes(repo, task.id, track.branch, "HEAD")
    # Go back to where this branch last met the integration branch, so no code lands,
    # committed or not. Tasks the worker created are kept.
    base = repo.git.merge_base(track.branch)
    backlog = repo.state_dir(schema.BACKLOG)
    at_base = set(repo.git.list_files_at(base, repo.relative(backlog)))
    new_tasks: dict[Path, bytes] = {
        path: path.read_bytes() for path in sorted(backlog.glob("*.md")) if repo.relative(path) not in at_base
    }
    doc = task.doc
    repo.git.reset_hard(base)
    for path, content in new_tasks.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    task = TaskRef(id=task.id, state=schema.CLAIMED, path=task.path, doc=doc)
    task = _move_task(repo, task, state, _history_entry(state, note=note))
    repo.git.add(MOSAIC_DIR)
    label = "awaiting input" if state == schema.AWAITING_INPUT else "dropped"
    repo.git.commit(f"mosaic: task {task.id} {label}: {task.title}")
    return task


def finish_await(repo: Repo) -> TaskRef:
    task = _worker_task(repo)
    if not task.doc.section(schema.SEC_QUESTIONS):
        raise Refused(
            "write the question under '## Questions' first: the decision needed, why it matters, and the options"
        )
    return _finish_without_code(repo, schema.AWAITING_INPUT, None)


def finish_drop(repo: Repo, reason: str | None = None) -> TaskRef:
    task = _worker_task(repo)
    if reason:
        task.doc.append_to_section(schema.SEC_RESULT, f"Dropped: {reason.strip()}")
        save(task.path, task.doc)
    if not task.doc.section(schema.SEC_RESULT):
        raise Refused("write the reason under '## Result' first, or pass --reason")
    return _finish_without_code(repo, schema.DROPPED, reason)


# --- the lead: landing ------------------------------------------------------------


def _ending_on_branch(repo: Repo, task_id: str, branch: str) -> str | None:
    for state in schema.WORKER_ENDINGS:
        prefix = f"{MOSAIC_DIR}/{state}/{task_id}_"
        if any(path.startswith(prefix) for path in repo.git.list_files_at(branch, f"{MOSAIC_DIR}/{state}")):
            return state
    return None


def _check_branch_mosaic_changes(repo: Repo, task_id: str, base: str, tip: str) -> None:
    """Refuse when the commits of a task branch changed task files it does not own."""
    own_prefixes = tuple(f"{MOSAIC_DIR}/{state}/{task_id}_" for state in schema.STATES)
    backlog = f"{MOSAIC_DIR}/{schema.BACKLOG}/"
    foreign: list[str] = []
    for fields in repo.git.changed_files(base, tip, MOSAIC_DIR):
        status, paths = fields[0], fields[1:]
        if all(path.startswith(own_prefixes) for path in paths):
            continue
        if status.startswith("A") and paths[0].startswith(backlog):
            continue
        foreign += paths
    if foreign:
        raise Refused(
            f"the branch of task {task_id} changed files under {MOSAIC_DIR}/ that it does not own:\n  "
            + "\n  ".join(foreign)
        )


_CONFLICT = "conflict"
_REJECTED_COMMIT = "rejected commit"


@dataclass
class _Landing:
    """The landing that is under way in the main checkout. Local state, kept in ``.mosaic/run/``.

    Recorded from the moment a landing starts changing the working tree, so that
    whatever stops it (a conflict, a commit that a hook rejects) it can be
    continued or backed out.
    """

    task: str
    attempts: int = 0  # how many times its commit was tried
    troubles: list[str] = field(default_factory=list)  # what kept it from going through at once
    tokens: int | None = None  # given with the first call, kept for the log entry

    def add_trouble(self, trouble: str) -> None:
        if trouble not in self.troubles:
            self.troubles.append(trouble)

    @staticmethod
    def load(repo: Repo) -> _Landing | None:
        path = repo.run_dir / _LANDING_MARKER
        return _Landing(**json.loads(path.read_text(encoding="utf-8"))) if path.is_file() else None

    def save(self, repo: Repo) -> None:
        repo.run_dir.mkdir(parents=True, exist_ok=True)
        (repo.run_dir / _LANDING_MARKER).write_text(json.dumps(asdict(self)), encoding="utf-8")

    @staticmethod
    def clear(repo: Repo) -> None:
        (repo.run_dir / _LANDING_MARKER).unlink(missing_ok=True)


def _landing_in_progress(repo: Repo) -> str | None:
    landing = _Landing.load(repo)
    return landing.task if landing else None


def _land_next(task_id: str, files: Sequence[str]) -> str:
    return (
        f"Resolve the files, then name each one you resolved:\n"
        f"  agentsmosaic land {task_id} --continue --resolved {shlex.join(files)}\n"
        f"Or back out: agentsmosaic land {task_id} --abort\n"
        "To see what each side did to each file: agentsmosaic conflict"
    )


def conflict_report(repo: Repo) -> dict[str, Any]:
    """The conflict of the landing in progress: each file, its kind, and what each side did to it."""
    repo.require_initialized()
    task_id = _landing_in_progress(repo)
    if task_id is None:
        raise Refused("no landing is in progress, so there is no conflict to show")
    _require_track_branch(repo, repo.find_track(repo.find_task(task_id).track))
    files = conflicts.report(repo, task_id)
    return {"task": task_id, "files": [file.as_dict() for file in files], "text": conflicts.render(files)}


_CONFLICT_MARKER = re.compile(r"^(<{7}|>{7})( |$)", re.MULTILINE)


def _has_conflict_markers(path: Path) -> bool:
    """Whether a file still holds git's conflict markers. A deleted file has none."""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except FileNotFoundError, IsADirectoryError:
        return False
    return _CONFLICT_MARKER.search(text) is not None


def _require_conflicts_resolved(repo: Repo, task_id: str, resolved: Sequence[str], allow_markers: bool) -> None:
    """Refuse to continue a landing unless the lead named every conflicted file as resolved.

    The lead resolves by editing files and runs no git, so it says which files it
    resolved. What is in a file cannot tell: a file that one side deleted and a
    binary file never get conflict markers, and a file may hold such lines for
    its own reasons. Markers left in a named file are still refused, as a
    safeguard against naming a file too early.
    """
    conflicted = repo.git.unmerged_files()
    named = {Path(name).as_posix() for name in resolved}
    not_named = [path for path in conflicted if path not in named]
    if not_named:
        raise MergeConflict(
            "these conflicted files were not named as resolved", not_named, _land_next(task_id, conflicted)
        )
    if allow_markers:
        return
    with_markers = [path for path in conflicted if _has_conflict_markers(repo.root / path)]
    if with_markers:
        raise MergeConflict(
            "these files still have conflict markers",
            with_markers,
            _land_next(task_id, conflicted) + "\nIf a file is meant to contain such lines, add --allow-markers.",
        )


def land(
    repo: Repo,
    task_id: str,
    tokens: int | None = None,
    resume: bool = False,
    abort: bool = False,
    accept_fingerprint: bool = False,
    resolved: Sequence[str] = (),
    allow_markers: bool = False,
) -> dict[str, Any]:
    """Land a finished task on the integration branch as one commit carrying code and state.

    The task branch is combined into a single commit (a squash). On a conflict the
    landing is left in progress and ``MergeConflict`` is raised. Resolve the files,
    then call again with ``resume=True`` and the files in ``resolved``; or
    ``abort=True`` to back out.
    """
    repo.require_initialized()
    task = repo.find_task(task_id)
    track = repo.find_track(task.track)
    _require_track_branch(repo, track)
    branch = repo.task_branch(task_id)

    landing = _Landing.load(repo)
    if landing and landing.task != task_id:
        raise Refused(
            f"the landing of task {landing.task} is still in progress; finish it with "
            f"'agentsmosaic land {landing.task} --continue' or back out with '--abort'"
        )
    if abort:
        if landing is None:
            raise Refused(f"no landing of task {task_id} is in progress, so there is nothing to back out")
        return _back_out_of_landing(repo, track, task, landing)

    if resume:
        if landing is None:
            raise Refused(f"no landing of task {task_id} is in progress")
        limit = _landing_attempts(repo)
        if landing.attempts >= limit:
            raise Refused(
                f"the commit of this landing was tried {landing.attempts} time(s), which is the limit "
                f"(limits.landing_attempts). Back out with 'agentsmosaic land {task_id} --abort', then hand the "
                f'task to the developer: agentsmosaic unclaim {task_id} --reason "..." --to awaiting_input'
            )
        _require_conflicts_resolved(repo, task_id, resolved, allow_markers)
        repo.git.add_all()
    else:
        if landing is not None:
            raise Refused(
                f"the landing of task {task_id} is already in progress; finish it with "
                f"'agentsmosaic land {task_id} --continue' or back out with '--abort'"
            )
        _require_clean(repo)
        if task.state != schema.CLAIMED:
            raise Refused(f"task {task_id} is in '{task.state}' on the integration branch, not claimed")
        if not repo.git.branch_exists(branch):
            raise Refused(f"the task's branch '{branch}' does not exist")
        ending = _ending_on_branch(repo, task_id, branch)
        if ending is None:
            raise Refused(
                f"the worker of task {task_id} has not finished: its branch still has the task as claimed. "
                "Send a worker back to it, or unclaim the task."
            )
        _check_branch_mosaic_changes(repo, task_id, "HEAD", branch)
        changes = fingerprint.differences(repo)
        if changes and not accept_fingerprint:
            raise Refused(
                "git hooks or config changed since the run started:\n  "
                + "\n  ".join(changes)
                + "\nLook at them. To continue anyway, land again with --accept-fingerprint."
            )
        if changes:
            fingerprint.record(repo)
        # From here the working tree changes, so the landing is on record whatever stops it.
        landing = _Landing(task=task_id)
        landing.save(repo)
        if not repo.git.merge_squash(branch):
            landing.add_trouble(_CONFLICT)
            landing.tokens = tokens
            landing.save(repo)
            conflicted = repo.git.unmerged_files()
            raise MergeConflict(
                f"landing task {task_id} stopped on a conflict; the landing is left in progress",
                conflicted,
                _land_next(task_id, conflicted),
                report=conflicts.render(conflicts.report(repo, task_id)),
            )

    if tokens is not None:
        landing.tokens = tokens
    return _commit_landing(repo, track, task_id, landing)


def _landing_attempts(repo: Repo) -> int:
    return repo.config.limit("landing_attempts") or 2


def _troubles_in_words(troubles: Sequence[str], landed: bool) -> str:
    words = {_CONFLICT: "a resolved conflict" if landed else "a conflict", _REJECTED_COMMIT: "a rejected commit"}
    return " and ".join(words[trouble] for trouble in troubles)


def _commit_landing(repo: Repo, track: TrackRef, task_id: str, landing: _Landing) -> dict[str, Any]:
    """Finish a landing whose changes are staged: add the notes and the log entry, and commit.

    The commit can fail: the repo's commit hooks run, and one may reject it. The
    notes and the log entry are then taken back, so that a retry writes them once
    and the entry says what the landing went through.
    """
    landed = repo.find_task(task_id)
    if landed.state not in schema.WORKER_ENDINGS:
        raise MosaicError(f"after landing, task {task_id} is in '{landed.state}'; expected a finished state")
    bookkeeping = {path: path.read_bytes() if path.exists() else None for path in (track.path, track.log_path)}
    notes = landed.doc.section(schema.SEC_NOTES)
    if notes:
        track.doc.append_to_section(schema.TSEC_NOTES, f"**From task {task_id} ({landed.title}):**\n\n{notes}")
        repo.save_track(track)
    suffix = f" tokens={landing.tokens}" if landing.tokens is not None else ""
    after = f" after {_troubles_in_words(landing.troubles, landed=True)}" if landing.troubles else ""
    _log(track, f"land `{task_id}` as {landed.state}{after}: {landed.title}{suffix}")
    repo.git.add(repo.relative(repo.tracks_dir))
    landing.attempts += 1
    landing.save(repo)
    try:
        repo.git.commit(f"{landed.title} [task {task_id}, {landed.state}]")
    except GitError as error:
        for path, content in bookkeeping.items():
            if content is None:
                path.unlink(missing_ok=True)
            else:
                path.write_bytes(content)
        repo.git.add(repo.relative(repo.tracks_dir))
        landing.add_trouble(_REJECTED_COMMIT)
        landing.save(repo)
        limit = _landing_attempts(repo)
        retry = (
            f"Fix what it reports, then: agentsmosaic land {task_id} --continue\n"
            if landing.attempts < limit
            else "That was the last attempt (limits.landing_attempts).\n"
        )
        raise CommitRejected(
            f"the commit of the landing of task {task_id} was rejected (attempt {landing.attempts} of {limit}); "
            "the landing is left in progress",
            error.output,
            f"{retry}Or back out: agentsmosaic land {task_id} --abort",
        ) from error
    _Landing.clear(repo)
    _discard_worktree(repo, task_id)
    if landed.state in (schema.DONE, schema.DROPPED):
        _drop_kept_work(repo, task_id)
    return {
        "task": task_id,
        "state": landed.state,
        "notes_added": bool(notes),
        "resolved_conflict": _CONFLICT in landing.troubles,
        "attempts": landing.attempts,
        "commit": repo.git.head(),
    }


def _back_out_of_landing(repo: Repo, track: TrackRef, task: TaskRef, landing: _Landing) -> dict[str, Any]:
    """Drop everything a landing in progress changed, and note in the log what stopped it.

    The note is what lets the board count this landing as one that did not go
    through. If even that commit is rejected, the note is dropped: the working
    tree must end clean.
    """
    repo.git.discard_changes()
    _Landing.clear(repo)
    result: dict[str, Any] = {"task": task.id, "aborted": True, "logged": False}
    if not landing.troubles:
        return result
    why = _troubles_in_words(landing.troubles, landed=False)
    _log(track, f"back out the landing of `{task.id}` after {why}: {task.title}")
    repo.git.add(repo.relative(track.log_path))
    try:
        repo.git.commit(f"mosaic: back out the landing of {task.id} after {why}")
    except GitError:
        repo.git.discard_changes()
    else:
        result["logged"] = True
    return result


# --- the lead: unclaim, answer, drop ------------------------------------------------


def unclaim(repo: Repo, task_id: str, reason: str, to: str | None = None) -> dict[str, Any]:
    """Take a claimed task back: from a worker that crashed, stalled or timed out, or after a landing was given up.

    The opposite of ``claim``. The worktree goes; what the worker made is kept
    on a branch (see ``_keep_work``). With attempts left the task returns to
    backlog; otherwise it goes to awaiting input with a question for the
    developer. The next attempt starts fresh from the integration branch: the
    kept branch is for reading and copying from, since it may be behind.
    """
    repo.require_initialized()
    task = repo.find_task(task_id)
    track = repo.find_track(task.track)
    _require_track_branch(repo, track)
    _require_clean(repo)
    if task.state != schema.CLAIMED:
        raise Refused(f"task {task_id} is in '{task.state}', not claimed")
    attempts = schema.claim_count(task.doc)
    limit = repo.config.limit("task_attempts") or 1
    target = to or (schema.BACKLOG if attempts < limit else schema.AWAITING_INPUT)
    if target not in (schema.BACKLOG, schema.AWAITING_INPUT):
        raise MosaicError("an unclaimed task goes to backlog or awaiting_input")
    kept = _keep_work(repo, task_id, track, attempts)
    _discard_worktree(repo, task_id)
    if target == schema.AWAITING_INPUT:
        work = (
            f"What the worker made is kept on the branch `{kept}`, to read or copy from. It is not landed, and it "
            "is deleted when this task lands or is dropped. To see what the worker changed:\n\n"
            f"    git diff {track.branch}...{kept}\n\n"
            if kept
            else ""
        )
        task.doc.append_to_section(
            schema.SEC_QUESTIONS,
            f"**Could not be completed ({now_iso()}).** Attempt {attempts} of {limit} ended with: {reason}.\n\n"
            f"{work}"
            "Decision needed: how to proceed with this task. Options:\n\n"
            "- retry with the stronger profile (add it to the track's `demanding` list)\n"
            "- allow more time (raise `limits.worker_timeout_minutes`)\n"
            "- split it into smaller tasks (back to the planner)\n"
            "- drop it",
        )
    task = _move_task(repo, task, target, _history_entry(target, note=reason, kept=kept))
    where = f"; work kept on `{kept}`" if kept else ""
    _log(track, f"unclaim `{task_id}` to {target} (attempt {attempts} of {limit}): {reason}{where}")
    repo.git.add(repo.relative(track.log_path))
    repo.git.commit(f"mosaic: unclaim {task_id} to {target}: {reason}")
    return {"task": task_id, "state": target, "attempts": attempts, "kept": kept}


def answer(repo: Repo, task_id: str, text: str) -> TaskRef:
    """Record the developer's answer in a task awaiting input and return it to backlog."""
    repo.require_initialized()
    task = repo.find_task(task_id)
    track = repo.find_track(task.track)
    _require_track_branch(repo, track)
    _require_clean(repo)
    if task.state != schema.AWAITING_INPUT:
        raise Refused(f"task {task_id} is in '{task.state}', not awaiting input")
    if not text.strip():
        raise Refused("the answer is empty")
    task.doc.append_to_section(schema.SEC_QUESTIONS, f"**Answer ({now_iso()}):** {text.strip()}")
    task = _move_task(repo, task, schema.BACKLOG, _history_entry(schema.BACKLOG, note="answered"))
    _log(track, f"answer recorded for `{task_id}`; back to backlog")
    repo.git.add(repo.relative(track.log_path))
    repo.git.commit(f"mosaic: answer {task_id}: {task.title}")
    return task


def lead_drop(repo: Repo, task_id: str, reason: str) -> TaskRef:
    """Drop a task that is in backlog or awaiting input, on the developer's decision."""
    repo.require_initialized()
    task = repo.find_task(task_id)
    track = repo.find_track(task.track)
    _require_track_branch(repo, track)
    _require_clean(repo)
    if task.state not in (schema.BACKLOG, schema.AWAITING_INPUT):
        raise Refused(f"task {task_id} is in '{task.state}'; only backlog or awaiting-input tasks are dropped here")
    if not reason.strip():
        raise Refused("a reason is required")
    task.doc.append_to_section(schema.SEC_RESULT, f"Dropped: {reason.strip()}")
    task = _move_task(repo, task, schema.DROPPED, _history_entry(schema.DROPPED, note=reason.strip()))
    _log(track, f"drop `{task_id}`: {reason.strip()}")
    repo.git.add(repo.relative(track.log_path))
    repo.git.commit(f"mosaic: drop {task_id}: {task.title}")
    _drop_kept_work(repo, task_id)
    return task


# --- the lead: watching ---------------------------------------------------------------


def _worktree_signature(worktree: Path) -> str:
    git = Git(worktree)
    digest = hashlib.sha256()
    digest.update(git.run("rev-parse", "HEAD", check=False).encode())
    for line in git.status_lines():
        digest.update(line.encode())
        path = worktree / line[3:].strip().strip('"')
        try:
            digest.update(str(path.stat().st_mtime_ns).encode())
        except OSError:
            pass
    return digest.hexdigest()


def check_workers(repo: Repo, track: TrackRef) -> list[dict[str, Any]]:
    """Look at each claimed task from outside: how long it has run and whether it still moves."""
    check_after = repo.config.limit("check_after_minutes") or 15
    timeout = repo.config.limit("worker_timeout_minutes") or 45
    memory_path = repo.run_dir / "checks.json"
    memory: dict[str, str] = {}
    if memory_path.is_file():
        memory = json.loads(memory_path.read_text(encoding="utf-8"))
    current = now()
    report: list[dict[str, Any]] = []
    for task in repo.tasks(state=schema.CLAIMED, track=track.full):
        entry = schema.last_claim(task.doc) or {}
        elapsed = minutes_between(str(entry.get("at")), current) if entry.get("at") else 0.0
        worktree = repo.worktree_path(task.id)
        branch = repo.task_branch(task.id)
        finished = repo.git.branch_exists(branch) and _ending_on_branch(repo, task.id, branch)
        if finished:
            verdict = "finished"
        elif not worktree.is_dir():
            verdict = "lost"
        elif elapsed >= timeout:
            verdict = "timeout"
        elif elapsed < check_after:
            verdict = "running"
        else:
            signature = _worktree_signature(worktree)
            verdict = "stalled" if memory.get(task.id) == signature else "progressing"
            memory[task.id] = signature
        report.append(
            {
                "task": task.id,
                "title": task.title,
                "worker": entry.get("by"),
                "minutes": round(elapsed, 1),
                "verdict": verdict,
                "ending": finished or None,
            }
        )
    claimed_ids = {item["task"] for item in report}
    memory = {task_id: signature for task_id, signature in memory.items() if task_id in claimed_ids}
    repo.run_dir.mkdir(parents=True, exist_ok=True)
    memory_path.write_text(json.dumps(memory), encoding="utf-8")
    return report


def status(repo: Repo, track: TrackRef) -> dict[str, Any]:
    """The board of one track."""
    tasks = repo.tasks(track=track.full)
    by_state: dict[str, list[dict[str, Any]]] = {state: [] for state in schema.STATES}
    for task in tasks:
        by_state[task.state].append(
            {
                "id": task.id,
                "title": task.title,
                "scope": task.doc.meta.get("scope"),
                "area": task.doc.meta.get("area"),
                "attempts": schema.claim_count(task.doc),
            }
        )
    surveyed = survey(repo, track)
    unfinished = len(by_state[schema.DROPPED]) + len(by_state[schema.AWAITING_INPUT])
    pause_limit = repo.config.limit("pause_after_unfinished") or 10
    tokens = 0
    troubled: list[str] = []
    if track.log_path.is_file():
        entries = track.log_path.read_text(encoding="utf-8").splitlines()
        # Only the tool's own entries are counted, not what the lead wrote in a note.
        log_text = "\n".join(line for line in entries if not _NOTE_ENTRY.match(line))
        tokens = sum(int(match) for match in _TOKENS.findall(log_text))
        troubled = _TROUBLED_LANDING.findall(log_text)
    budget = repo.config.limit("track_tokens")
    return {
        "track": track.full,
        "kind": track.doc.meta.get("kind"),
        "branch": track.branch,
        "baseline_commit": track.doc.meta.get("baseline_commit"),
        "specs_commit": track.doc.meta.get("specs_commit"),
        "setup_done": bool(track.doc.meta.get("setup_done")),
        "closed_at": track.doc.meta.get("closed_at"),
        "counts": {state: len(items) for state, items in by_state.items()},
        "tasks": by_state,
        "ready": [item.task.id for item in surveyed if item.ready],
        "waiting": {item.task.id: item.reasons for item in surveyed if not item.ready},
        "unfinished": unfinished,
        "pause_after_unfinished": pause_limit,
        "troubled_landings": len(troubled),
        "landing_conflicts": sum(_CONFLICT in trouble for trouble in troubled),
        "rejected_commits": sum(_REJECTED_COMMIT in trouble for trouble in troubled),
        "stop_after_troubled_landings": repo.config.limit("stop_after_troubled_landings") or 3,
        "landing_in_progress": _landing_in_progress(repo),
        "tokens": tokens,
        "token_budget": budget,
        "over_budget": bool(budget is not None and tokens >= budget),
        "fingerprint_changes": fingerprint.differences(repo),
    }


# --- closing -----------------------------------------------------------------------


def close_track(repo: Repo, track: TrackRef) -> dict[str, Any]:
    """Mark a track closed and return the facts for the closing report."""
    _require_track_branch(repo, track)
    board = status(repo, track)
    if board["counts"][schema.CLAIMED]:
        raise Refused("tasks are still claimed; land or unclaim them before closing the track")
    track.doc.meta["closed_at"] = now_iso()
    repo.save_track(track)
    _log(track, "track closed")
    # The closing commit also carries the pull request description and, when the
    # track uses specs, the review page's new status line.
    repo.git.add_all()
    if repo.git.has_staged():
        repo.git.commit(f"mosaic: close track {track.full}")
    board["closed_at"] = track.doc.meta["closed_at"]
    board["final_commit"] = repo.git.head()
    board["pr_description_file"] = repo.relative(track.pr_path)
    board["kept_work"] = _kept_work(repo, track)
    return board


def _kept_work(repo: Repo, track: TrackRef) -> list[dict[str, str]]:
    """The kept branches of the track's tasks that neither landed nor were dropped.

    Closing reports them and deletes nothing: they hold work that exists nowhere
    else, so whether it is still needed is the developer's call.
    """
    main = Git(repo.main_root)
    return [
        {"task": task.id, "state": task.state, "branch": branch}
        for task in repo.tasks(track=track.full)
        for branch in main.branches(repo.kept_branch(task.id))
    ]


# --- checks over everything ---------------------------------------------------------


def validate_all(repo: Repo) -> list[str]:
    repo.require_initialized()
    problems: list[str] = []
    _ = repo.config
    for track in repo.tracks():
        problems += [f"{repo.relative(track.path)}: {p}" for p in schema.validate_track(track.doc)]
    ids: dict[str, str] = {}
    for task in repo.tasks():
        location = repo.relative(task.path)
        problems += [f"{location}: {p}" for p in schema.validate_task(task.doc, task.state)]
        if not task.path.name.startswith(task.id + "_"):
            problems.append(f"{location}: the filename does not start with the task's id")
        if task.id in ids:
            problems.append(f"{location}: id '{task.id}' is also used by {ids[task.id]}")
        ids[task.id] = location
    return problems


def export(repo: Repo) -> dict[str, Any]:
    """Everything as plain data, for loading elsewhere (for example into a database)."""
    repo.require_initialized()
    return {
        "schema": SCHEMA_VERSION,
        "tracks": [
            {"file": repo.relative(track.path), "meta": track.doc.meta, "sections": track.doc.sections}
            for track in repo.tracks()
        ],
        "tasks": [
            {
                "file": repo.relative(task.path),
                "state": task.state,
                "meta": task.doc.meta,
                "sections": task.doc.sections,
            }
            for task in repo.tasks()
        ],
    }
