"""The ``agentsmosaic`` command line."""

import argparse
import json
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from . import __version__, fingerprint, hooks, ops, schema
from .errors import CommitRejected, MergeConflict, MosaicError
from .store import Repo

PLUGIN_ROOT = Path(__file__).resolve().parents[2]

Handler = Callable[[argparse.Namespace], Any]


def _repo(args: argparse.Namespace) -> Repo:
    repo = Repo(Path(args.directory).resolve())
    repo.require_initialized()
    return repo


def _print(args: argparse.Namespace, data: Any, text: str) -> None:
    if args.json:
        print(json.dumps(data, indent=2, default=str))
    else:
        print(text)


# --- handlers ------------------------------------------------------------------


def _init(args: argparse.Namespace) -> None:
    repo = ops.init(Path(args.directory).resolve(), commit=not args.no_commit)
    _print(args, {"mosaic": str(repo.mosaic)}, f"Set up {repo.mosaic}")


def _track_create(args: argparse.Namespace) -> None:
    track = ops.create_track(_repo(args), args.name, args.kind, args.specs_commit)
    _print(
        args,
        {"track": track.full, "branch": track.branch, "file": str(track.path)},
        f"Track {track.full} started on branch {track.branch}\nTrack file: {track.path}",
    )


def _track_list(args: argparse.Namespace) -> None:
    repo = _repo(args)
    here = {t.full: t for t in repo.tracks()}
    names = sorted(set(here) | set(ops.track_branches(repo)))
    data = [
        {
            "track": name,
            "branch": repo.track_branch(name),
            "kind": here[name].doc.meta.get("kind") if name in here else None,
            "closed_at": here[name].doc.meta.get("closed_at") if name in here else None,
            "on_this_branch": name in here,
        }
        for name in names
    ]
    lines = [
        f"{item['track']}  "
        + (
            f"({item['kind']}, {'closed' if item['closed_at'] else 'open'})"
            if item["on_this_branch"]
            else "(on its own branch)"
        )
        for item in data
    ]
    _print(args, data, "\n".join(lines) or "No tracks.")


def _track_switch(args: argparse.Namespace) -> None:
    full = ops.switch_to_track(_repo(args), args.reference)
    _print(args, {"track": full}, f"Switched to the integration branch of track {full}.")


def _config(args: argparse.Namespace) -> None:
    print(json.dumps(_repo(args).config.data, indent=2, default=str))


def _track_show(args: argparse.Namespace) -> None:
    repo = _repo(args)
    track = repo.resolve_track(args.track)
    print(track.path.read_text(encoding="utf-8"), end="")


def _track_plan_done(args: argparse.Namespace) -> None:
    repo = _repo(args)
    result = ops.plan_done(repo, repo.resolve_track(args.track))
    text = f"Plan committed: {result['tasks']} task(s)."
    if result["notices"]:
        text += "\nNotices:\n  " + "\n  ".join(result["notices"])
    _print(args, result, text)


def _track_setup_done(args: argparse.Namespace) -> None:
    repo = _repo(args)
    ops.setup_done(repo, repo.resolve_track(args.track))
    _print(args, {"setup_done": True}, "Setup step committed. Tasks can now be claimed.")


def _track_close(args: argparse.Namespace) -> None:
    repo = _repo(args)
    board = ops.close_track(repo, repo.resolve_track(args.track))
    text = _board_text(board) + f"\nClosed. Final commit: {board['final_commit']}"
    if board["kept_work"]:
        text += "\nWork that did not land is still kept on these branches. Delete each with 'git branch -D' when"
        text += " it is no longer needed:"
        for kept in board["kept_work"]:
            text += f"\n  {kept['branch']}  (task {kept['task']}, {kept['state']})"
    _print(args, board, text)


def _create(args: argparse.Namespace) -> None:
    repo = _repo(args)
    track = repo.find_track(args.track) if args.track else None
    task = ops.create_task(
        repo,
        title=args.title,
        task_type=args.type,
        scope=args.scope,
        area=args.area,
        track=track,
        depends_on=args.depends_on or [],
        priority=args.priority,
        discovered_during=args.discovered_during,
        rules=args.rules or [],
    )
    _print(
        args,
        {"task": task.id, "file": str(task.path)},
        f"Task {task.id} created: {task.path}\nFill in its sections; it is not committed yet.",
    )


def _show(args: argparse.Namespace) -> None:
    print(ops.brief(_repo(args), args.task, PLUGIN_ROOT), end="")


def _ready(args: argparse.Namespace) -> None:
    repo = _repo(args)
    track = repo.resolve_track(args.track)
    surveyed = ops.survey(repo, track)
    data = [
        {
            "task": item.task.id,
            "title": item.task.title,
            "ready": item.ready,
            "reasons": item.reasons,
            "execution": ops.execution_for(repo, item.task, track).as_dict(),
        }
        for item in surveyed
    ]
    lines: list[str] = []
    for item in data:
        if item["ready"]:
            execution = item["execution"]
            lines.append(
                f"READY  {item['task']}  {item['title']}  "
                f"[{execution['profile']}: model {execution['model']}, effort {execution['effort']}]"
            )
        else:
            lines.append(f"wait   {item['task']}  {item['title']}  ({'; '.join(item['reasons'])})")
    _print(args, data, "\n".join(lines) or "No tasks in backlog.")


def _claim(args: argparse.Namespace) -> None:
    result = ops.claim(_repo(args), args.task, by=args.by, allow_overlap=args.allow_overlap)
    execution = result["execution"]
    text = (
        f"Claimed {result['task']}: {result['title']}\n"
        f"Worker: {result['worker']}\n"
        f"Worktree: {result['worktree']}\n"
        f"Branch: {result['branch']}\n"
        f"Run with: model {execution['model']}, effort {execution['effort']} ({execution['profile']} profile)\n"
        f"Alternatives: {execution['alt_min']} to {execution['alt_max']}"
    )
    if result["setup_error"]:
        text += f"\nWARNING: the worktree setup command failed: {result['setup_error']}"
    _print(args, result, text)


def _done(args: argparse.Namespace) -> None:
    task = ops.finish_done(_repo(args))
    _print(args, {"task": task.id, "state": task.state}, f"Task {task.id} finished and committed. Report to the lead.")


def _await(args: argparse.Namespace) -> None:
    task = ops.finish_await(_repo(args))
    _print(
        args,
        {"task": task.id, "state": task.state},
        f"Task {task.id} is awaiting input. Code changes were discarded. Report to the lead.",
    )


def _drop(args: argparse.Namespace) -> None:
    repo = _repo(args)
    if args.task:
        task = ops.lead_drop(repo, args.task, args.reason or "")
    else:
        task = ops.finish_drop(repo, args.reason)
    _print(args, {"task": task.id, "state": task.state}, f"Task {task.id} dropped.")


def _land(args: argparse.Namespace) -> None:
    result = ops.land(
        _repo(args),
        args.task,
        tokens=args.tokens,
        resume=args.resume,
        abort=args.abort,
        accept_fingerprint=args.accept_fingerprint,
        resolved=args.resolved,
        allow_markers=args.allow_markers,
    )
    if result.get("aborted"):
        _print(args, result, f"Landing of {args.task} backed out; nothing was landed.")
        return
    text = f"Landed {result['task']} as {result['state']} (commit {result['commit']})."
    if result["resolved_conflict"]:
        text += ' Log how you resolved the conflict: agentsmosaic log "..."'
    if result["notes_added"]:
        text += " Its notes were added to the track file."
    _print(args, result, text)


def _conflict(args: argparse.Namespace) -> None:
    result = ops.conflict_report(_repo(args))
    text = result.pop("text")
    _print(args, result, text or f"The landing of {result['task']} has no conflicted files left.")


def _unclaim(args: argparse.Namespace) -> None:
    result = ops.unclaim(_repo(args), args.task, args.reason, to=args.to)
    work = f"Its work is kept on the branch {result['kept']}." if result["kept"] else "The worker had made nothing."
    _print(args, result, f"Unclaimed {result['task']} to {result['state']} after attempt {result['attempts']}. {work}")


def _answer(args: argparse.Namespace) -> None:
    text = Path(args.file).read_text(encoding="utf-8") if args.file else (args.text or "")
    task = ops.answer(_repo(args), args.task, text)
    _print(args, {"task": task.id, "state": task.state}, f"Answer recorded. Task {task.id} is back in backlog.")


def _log(args: argparse.Namespace) -> None:
    repo = _repo(args)
    ops.add_log(repo, repo.resolve_track(args.track), args.text)
    _print(args, {"logged": True}, "Logged.")


def _board_text(board: dict[str, Any]) -> str:
    counts = board["counts"]
    lines = [
        f"Track {board['track']} ({board['kind']}) on {board['branch']}",
        f"Baseline {board['baseline_commit']}"
        + (f", specs at {board['specs_commit']}" if board["specs_commit"] else ""),
        "  ".join(f"{state}: {counts[state]}" for state in schema.STATES),
    ]
    if not board["setup_done"]:
        lines.append("The setup step is not done yet.")
    for state in (schema.CLAIMED, schema.AWAITING_INPUT, schema.DROPPED):
        for item in board["tasks"][state]:
            lines.append(f"  {state}: {item['id']}  {item['title']}")
    if board["ready"]:
        lines.append("Ready: " + ", ".join(board["ready"]))
    if board["unfinished"] >= board["pause_after_unfinished"]:
        lines.append(
            f"PAUSE: {board['unfinished']} tasks are dropped or awaiting input "
            f"(limit {board['pause_after_unfinished']}). Ask the developer whether to continue."
        )
    if board["troubled_landings"] >= board["stop_after_troubled_landings"]:
        lines.append(
            f"STOP: {board['troubled_landings']} landings did not go through at once "
            f"(limit {board['stop_after_troubled_landings']}): {board['landing_conflicts']} with a conflict, "
            f"{board['rejected_commits']} with a rejected commit. Something is wrong with the track. "
            "Stop dispatching and bring it to the developer."
        )
    if board["landing_in_progress"]:
        lines.append(f"A landing is in progress: task {board['landing_in_progress']}.")
    if board["token_budget"] is not None:
        lines.append(
            f"Tokens: {board['tokens']} of {board['token_budget']}" + (" (over budget)" if board["over_budget"] else "")
        )
    for change in board["fingerprint_changes"]:
        lines.append(f"WARNING: {change}")
    return "\n".join(lines)


def _status(args: argparse.Namespace) -> None:
    repo = _repo(args)
    board = ops.status(repo, repo.resolve_track(args.track))
    _print(args, board, _board_text(board))


def _check(args: argparse.Namespace) -> None:
    repo = _repo(args)
    report = ops.check_workers(repo, repo.resolve_track(args.track))
    lines = [f"{item['verdict']:<12}{item['task']}  {item['minutes']} min  {item['title']}" for item in report]
    _print(args, report, "\n".join(lines) or "No tasks are claimed.")


def _validate(args: argparse.Namespace) -> int:
    problems = ops.validate_all(_repo(args))
    _print(args, {"problems": problems}, "\n".join(problems) or "All files are valid.")
    return 4 if problems else 0


def _export(args: argparse.Namespace) -> None:
    print(json.dumps(ops.export(_repo(args)), indent=2, default=str))


def _fingerprint(args: argparse.Namespace) -> int:
    repo = _repo(args)
    if args.action == "record":
        fingerprint.record(repo)
        _print(args, {"recorded": True}, "Fingerprint of git hooks and config recorded.")
        return 0
    changes = fingerprint.differences(repo)
    if not fingerprint.recorded(repo):
        _print(args, {"recorded": False}, "No fingerprint has been recorded in this checkout.")
        return 0
    _print(args, {"changes": changes}, "\n".join(changes) or "No changes to git hooks or config.")
    return 5 if changes else 0


def _hook(args: argparse.Namespace) -> int:
    return hooks.run(args.event)


# --- parser --------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="agentsmosaic",
        description="File-based, in-repo task management for parallel agents.",
    )
    parser.add_argument("-C", dest="directory", default=".", help="run as if started in this folder")
    parser.add_argument("--json", action="store_true", help="print machine-readable output")
    parser.add_argument("--version", action="version", version=f"agentsmosaic {__version__}")
    commands = parser.add_subparsers(dest="command", required=True)

    def add(name: str, handler: Handler, help_text: str) -> argparse.ArgumentParser:
        sub = commands.add_parser(name, help=help_text)
        sub.set_defaults(handler=handler)
        return sub

    sub = add("init", _init, "create .mosaic/ in this repo")
    sub.add_argument("--no-commit", action="store_true", help="do not commit the new folder")

    track = commands.add_parser("track", help="track operations")
    track_commands = track.add_subparsers(dest="track_command", required=True)

    def add_track(name: str, handler: Handler, help_text: str, takes_track: bool = True) -> argparse.ArgumentParser:
        sub = track_commands.add_parser(name, help=help_text)
        sub.set_defaults(handler=handler)
        if takes_track:
            sub.add_argument("track", nargs="?", help="track id or name; default: the current branch's track")
        return sub

    sub = add_track("create", _track_create, "start a track on a new integration branch", takes_track=False)
    sub.add_argument("--name", required=True)
    sub.add_argument("--kind", required=True, choices=schema.KINDS)
    sub.add_argument("--specs-commit", help="the last specs commit this track considers")
    add_track("list", _track_list, "list tracks", takes_track=False)
    add_track("switch", _track_switch, "switch to a track's integration branch", takes_track=False).add_argument(
        "reference", help="track id, name, or full form"
    )
    add_track("show", _track_show, "print a track file")
    add_track("plan-done", _track_plan_done, "validate the plan and commit it")
    add_track("setup-done", _track_setup_done, "commit the lead's setup step and open the track for work")
    add_track("close", _track_close, "mark the track closed and print the closing facts")

    sub = add("create", _create, "write a new task into backlog")
    sub.add_argument("--title", required=True)
    sub.add_argument("--type", required=True, choices=schema.TASK_TYPES)
    sub.add_argument("--scope", required=True, choices=schema.SCOPES)
    sub.add_argument("--area", required=True)
    sub.add_argument("--track")
    sub.add_argument("--depends-on", nargs="*", metavar="TASK")
    sub.add_argument("--priority", default="normal", choices=schema.PRIORITIES)
    sub.add_argument("--discovered-during", metavar="TASK")
    sub.add_argument("--rules", nargs="*", metavar="RULE")

    add("show", _show, "print everything a worker needs for a task").add_argument("task")
    add("ready", _ready, "list backlog tasks and whether each can be claimed").add_argument("track", nargs="?")

    sub = add("claim", _claim, "claim a task and create its worktree")
    sub.add_argument("task")
    sub.add_argument("--by", help="the worker's name")
    sub.add_argument("--allow-overlap", action="store_true", help="claim despite a claimed task in the same area")

    add("done", _done, "worker: finish the task (run in its worktree)")
    add("await", _await, "worker: end the task as awaiting input (run in its worktree)")
    sub = add("drop", _drop, "drop a task: a worker in its worktree, or the lead by id")
    sub.add_argument("task", nargs="?")
    sub.add_argument("--reason")

    sub = add("land", _land, "land a finished task on the integration branch as one commit")
    sub.add_argument("task")
    sub.add_argument("--tokens", type=int, help="the worker's reported token use")
    sub.add_argument("--continue", dest="resume", action="store_true", help="finish after resolving conflicts")
    sub.add_argument(
        "--resolved", nargs="+", default=[], metavar="FILE", help="with --continue: each conflicted file you resolved"
    )
    sub.add_argument(
        "--allow-markers", action="store_true", help="with --continue: a resolved file may hold conflict-marker lines"
    )
    sub.add_argument("--abort", action="store_true", help="back out of a conflicted landing")
    sub.add_argument("--accept-fingerprint", action="store_true")

    add("conflict", _conflict, "show the conflict of the landing in progress: each file and what each side did")

    sub = add("unclaim", _unclaim, "take back a claimed task; what the worker made is kept on a branch")
    sub.add_argument("task")
    sub.add_argument("--reason", required=True)
    sub.add_argument("--to", choices=(schema.BACKLOG, schema.AWAITING_INPUT))

    sub = add("answer", _answer, "record the developer's answer and return the task to backlog")
    sub.add_argument("task")
    group = sub.add_mutually_exclusive_group(required=True)
    group.add_argument("--text")
    group.add_argument("-f", "--file")

    sub = add("log", _log, "lead: add a written entry to the track's log")
    sub.add_argument("text")
    sub.add_argument("--track")
    add("status", _status, "show a track's board").add_argument("track", nargs="?")
    add("check", _check, "look at running workers from outside").add_argument("track", nargs="?")
    add("config", _config, "print the effective configuration as JSON")
    add("validate", _validate, "check every task and track file")
    add("export", _export, "print all tasks and tracks as JSON")
    add("fingerprint", _fingerprint, "record or check git hooks and config").add_argument(
        "action", choices=("record", "check")
    )
    add("hook", _hook, "run a Claude Code hook (internal)").add_argument("event")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        result = args.handler(args)
        return int(result) if isinstance(result, int) else 0
    except MergeConflict as exc:
        print(f"agentsmosaic: {exc}", file=sys.stderr)
        if exc.report:
            print(exc.report, file=sys.stderr)
        else:
            for path in exc.files:
                print(f"  conflict: {path}", file=sys.stderr)
        if exc.next_step:
            print(exc.next_step, file=sys.stderr)
        return exc.exit_code
    except CommitRejected as exc:
        print(f"agentsmosaic: {exc}", file=sys.stderr)
        print(exc.output.strip(), file=sys.stderr)
        print(exc.next_step, file=sys.stderr)
        return exc.exit_code
    except MosaicError as exc:
        print(f"agentsmosaic: {exc}", file=sys.stderr)
        return exc.exit_code


if __name__ == "__main__":
    sys.exit(main())
