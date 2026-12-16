"""The workflow against a real git repo: plan, claim, finish, land, and the other endings."""

import subprocess
from pathlib import Path

import pytest

from agentsmosaic import cli, fingerprint, ops, schema
from agentsmosaic.errors import CommitRejected, MergeConflict, Refused, ValidationFailed
from agentsmosaic.store import Repo, TaskRef
from conftest import Planned, fill, git, record_decision, with_local_config, worker_repo


def commit_work(worktree: Path, message: str = "work") -> None:
    """What a worker does itself with git, inside its worktree."""
    git(worktree, "add", "--all")
    git(worktree, "commit", "-m", message)


def finish(planned: Planned, claim: dict, file: str, content: str | bytes | None) -> None:
    """A worker changes one file (``None`` deletes it), records its decision, and finishes the task."""
    worktree = Path(claim["worktree"])
    if content is None:
        (worktree / file).unlink()
    elif isinstance(content, bytes):
        (worktree / file).write_bytes(content)
    else:
        (worktree / file).write_text(content, encoding="utf-8")
    worker = worker_repo(claim)
    record_decision(worker, worker.current_task())
    commit_work(worktree)
    ops.finish_done(worker)


# --- setup and planning -----------------------------------------------------------


def test_init_creates_the_folders_and_commits(repo: Repo) -> None:
    for state in schema.STATES:
        assert (repo.mosaic / state).is_dir()
    assert (repo.mosaic / "config.yaml").is_file()
    assert "run/" in (repo.mosaic / ".gitignore").read_text(encoding="utf-8")
    assert repo.git.is_clean()
    assert fingerprint.recorded(repo)
    assert ops.validate_all(repo) == []


def test_init_twice_changes_nothing(repo: Repo) -> None:
    head = repo.git.head()
    ops.init(repo.root)
    assert repo.git.head() == head


def test_create_track_makes_the_branch_and_pins_the_baseline(repo: Repo) -> None:
    baseline = repo.git.head()
    track = ops.create_track(repo, "Reminders to queue", schema.KIND_REFACTOR)
    assert repo.git.current_branch() == track.branch == f"mosaic/{track.full}"
    assert track.doc.meta["baseline_commit"] == baseline
    assert track.full.endswith("_reminders_to_queue")
    assert track.log_path.is_file()
    assert repo.find_track(track.id).full == track.full
    assert repo.find_track("reminders_to_queue").full == track.full


def test_plan_done_refuses_an_incomplete_plan(repo: Repo) -> None:
    track = ops.create_track(repo, "Greeting", schema.KIND_CHANGE)
    task = ops.create_task(repo, "Change the greeting", "feature", "focused", "greeting", track=track)
    with pytest.raises(ValidationFailed) as caught:
        ops.plan_done(repo, track)
    text = str(caught.value)
    assert "Intent" in text and "Readiness checks" in text and "Goal" in text
    assert repo.find_task(task.id).state == schema.BACKLOG


def test_plan_done_reports_unknown_dependencies_and_cycles(repo: Repo) -> None:
    track = ops.create_track(repo, "Greeting", schema.KIND_CHANGE)
    track.doc.set_section(schema.TSEC_INTENT, "Change it.")
    track.doc.set_section(schema.TSEC_READY, "true")
    repo.save_track(track)
    first = ops.create_task(repo, "One", "feature", "focused", "a", track=track, depends_on=["zzzz9999"])
    second = ops.create_task(repo, "Two", "feature", "focused", "b", track=track)
    third = ops.create_task(repo, "Three", "feature", "focused", "c", track=track, depends_on=[second.id])
    second.doc.meta["depends_on"] = [third.id]
    for task in (first, second, third):
        fill(repo, task)
    with pytest.raises(ValidationFailed) as caught:
        ops.plan_done(repo, track)
    assert "unknown task" in str(caught.value) and "cycle" in str(caught.value)


# --- selecting and claiming -------------------------------------------------------


def test_nothing_is_ready_before_the_setup_step(repo: Repo) -> None:
    track = ops.create_track(repo, "Greeting", schema.KIND_CHANGE)
    track.doc.set_section(schema.TSEC_INTENT, "Change it.")
    track.doc.set_section(schema.TSEC_READY, "true")
    repo.save_track(track)
    fill(repo, ops.create_task(repo, "One", "feature", "focused", "a", track=track))
    ops.plan_done(repo, track)
    assert not any(item.ready for item in ops.survey(repo, repo.find_track(track.full)))
    ops.setup_done(repo, repo.find_track(track.full))
    assert all(item.ready for item in ops.survey(repo, repo.find_track(track.full)))


def test_claim_commits_the_claim_and_creates_the_worktree(planned: Planned) -> None:
    repo, task = planned.repo, planned.tasks[0]
    claim = ops.claim(repo, task.id)
    worktree = Path(claim["worktree"])
    assert repo.git.is_clean()
    assert repo.find_task(task.id).state == schema.CLAIMED
    assert worktree.is_dir()
    assert worker_repo(claim).current_task().state == schema.CLAIMED
    assert git(worktree, "rev-parse", "--abbrev-ref", "HEAD") == f"mosaic-task/{task.id}"
    assert claim["execution"]["profile"] == "focused"


def test_a_claimed_task_cannot_be_claimed_again(planned: Planned) -> None:
    ops.claim(planned.repo, planned.tasks[0].id)
    with pytest.raises(Refused):
        ops.claim(planned.repo, planned.tasks[0].id)


def test_dependencies_first_list_and_area_hold_tasks_back(repo: Repo) -> None:
    track = ops.create_track(repo, "Ordering", schema.KIND_CHANGE)
    track.doc.set_section(schema.TSEC_INTENT, "Order things.")
    track.doc.set_section(schema.TSEC_READY, "true")
    base = ops.create_task(repo, "Baseline tests", "test", "focused", "tests", track=track)
    dependent = ops.create_task(repo, "Uses base", "feature", "focused", "a", track=track, depends_on=[base.id])
    same_area = ops.create_task(repo, "Same area", "feature", "focused", "tests", track=track)
    free = ops.create_task(repo, "Free", "feature", "focused", "b", track=track)
    for task in (base, dependent, same_area, free):
        fill(repo, task)
    track.doc.meta["first"] = [base.id]
    repo.save_track(track)
    ops.plan_done(repo, track)
    ops.setup_done(repo, repo.find_track(track.full))

    ready = {item.task.id for item in ops.survey(repo, repo.find_track(track.full)) if item.ready}
    assert ready == {base.id}
    for held in (dependent, same_area, free):
        with pytest.raises(Refused):
            ops.claim(repo, held.id)


def test_parallel_limit(planned: Planned) -> None:
    repo = with_local_config(planned.repo, "limits:\n  parallel_workers: 1\n")
    ops.claim(repo, planned.tasks[0].id)
    with pytest.raises(Refused):
        ops.claim(repo, planned.tasks[1].id)


def test_demanding_task_gets_the_demanding_profile(planned: Planned) -> None:
    repo, track = planned.repo, planned.track
    track.doc.meta["demanding"] = [planned.tasks[0].id]
    repo.save_track(track)
    ops.plan_done(repo, track)
    assert ops.claim(repo, planned.tasks[0].id)["execution"]["profile"] == "demanding"
    assert ops.claim(repo, planned.tasks[1].id)["execution"]["profile"] == "focused"


# --- the worker -------------------------------------------------------------------


def test_brief_carries_the_task_the_guidance_and_the_readiness_checks(planned: Planned) -> None:
    repo, track = planned.repo, planned.track
    track.doc.set_section(schema.TSEC_GUIDELINES, "Use the shared formatter.")
    repo.save_track(track)
    ops.plan_done(repo, track)
    text = ops.brief(repo, planned.tasks[0].id)
    assert planned.tasks[0].title in text
    assert "Use the shared formatter." in text
    assert "python -c 'import app'" in text
    assert f"git merge {track.branch}" in text


def test_done_is_refused_until_the_decision_is_recorded(planned: Planned) -> None:
    claim = ops.claim(planned.repo, planned.tasks[0].id)
    worker = worker_repo(claim)
    with pytest.raises(Refused) as caught:
        ops.finish_done(worker)
    assert "Rationale" in str(caught.value)
    assert worker.current_task().state == schema.CLAIMED


def test_done_is_refused_when_the_worker_changed_another_task_file(planned: Planned) -> None:
    claim = ops.claim(planned.repo, planned.tasks[0].id)
    worker = worker_repo(claim)
    record_decision(worker, worker.current_task())
    other = worker.find_task(planned.tasks[1].id)
    other.doc.set_section(schema.SEC_GOAL, "Changed by the wrong worker.")
    worker.save_task(other)
    with pytest.raises(Refused):
        ops.finish_done(worker)


def test_done_and_land_put_one_commit_on_the_integration_branch(planned: Planned) -> None:
    repo, task = planned.repo, planned.tasks[0]
    before = int(git(repo.root, "rev-list", "--count", "HEAD"))
    claim = ops.claim(repo, task.id)
    finish(planned, claim, "app.py", "def greet():\n    return 'good morning'\n")

    result = ops.land(repo, task.id, tokens=1200)
    assert result["state"] == schema.DONE
    assert "good morning" in (repo.root / "app.py").read_text(encoding="utf-8")
    assert repo.find_task(task.id).state == schema.DONE
    assert repo.git.is_clean()
    # one commit for the claim, one for the landed task
    assert int(git(repo.root, "rev-list", "--count", "HEAD")) == before + 2
    assert git(repo.root, "rev-list", "--count", "--merges", "HEAD") == "0"
    assert not Path(claim["worktree"]).exists()
    assert not repo.git.branch_exists(claim["branch"])
    assert ops.status(repo, repo.find_track(planned.track.full))["tokens"] == 1200


def test_land_is_refused_while_the_worker_has_not_finished(planned: Planned) -> None:
    ops.claim(planned.repo, planned.tasks[0].id)
    with pytest.raises(Refused):
        ops.land(planned.repo, planned.tasks[0].id)


def test_notes_for_the_track_reach_the_track_file(planned: Planned) -> None:
    repo, task = planned.repo, planned.tasks[0]
    claim = ops.claim(repo, task.id)
    worker = worker_repo(claim)
    current = worker.current_task()
    current.doc.set_section(schema.SEC_NOTES, "The formatter lives in app.py.")
    record_decision(worker, current)
    commit_work(Path(claim["worktree"]))
    ops.finish_done(worker)
    assert ops.land(repo, task.id)["notes_added"]
    assert "The formatter lives in app.py." in repo.find_track(planned.track.full).doc.section(schema.TSEC_NOTES)


# --- staying up to date -----------------------------------------------------------


def test_done_is_refused_when_the_branch_is_behind(planned: Planned) -> None:
    repo = planned.repo
    first = ops.claim(repo, planned.tasks[0].id)
    second = ops.claim(repo, planned.tasks[1].id)
    finish(planned, first, "app.py", "def greet():\n    return 'good morning'\n")
    ops.land(repo, planned.tasks[0].id)

    worktree = Path(second["worktree"])
    (worktree / "other.py").write_text("VALUE = 2\n", encoding="utf-8")
    worker = worker_repo(second)
    record_decision(worker, worker.current_task())
    commit_work(worktree)
    with pytest.raises(Refused) as caught:
        ops.finish_done(worker)
    # the integration branch is two commits ahead; only the landed one counts
    assert "1 landed commit(s) behind" in str(caught.value)

    git(worktree, "merge", planned.track.branch, "-m", "update")
    ops.finish_done(worker)
    ops.land(repo, planned.tasks[1].id)
    assert "good morning" in (repo.root / "app.py").read_text(encoding="utf-8")
    assert (repo.root / "other.py").read_text(encoding="utf-8") == "VALUE = 2\n"
    # the worker's own commits and its merge collapse into one landed commit
    assert git(repo.root, "rev-list", "--count", "--merges", "HEAD") == "0"


def test_bookkeeping_commits_do_not_put_a_branch_behind(planned: Planned) -> None:
    """Commits that change only ``.mosaic/`` bring a worker nothing to merge, so they do not hold it back."""
    repo = planned.repo
    first = ops.claim(repo, planned.tasks[0].id)
    # After the first worker started: a claim, a note in the log, and a task that ends without code.
    second = ops.claim(repo, planned.tasks[1].id)
    ops.add_log(repo, repo.find_track(planned.track.full), "the second worker asked about the setup")
    ops.finish_drop(worker_repo(second), "not needed")
    assert ops.land(repo, planned.tasks[1].id)["state"] == schema.DROPPED
    assert int(git(Path(first["worktree"]), "rev-list", "--count", f"HEAD..{planned.track.branch}")) == 3

    finish(planned, first, "app.py", MORNING)
    assert ops.land(repo, planned.tasks[0].id)["state"] == schema.DONE


def test_done_is_refused_during_an_unfinished_merge(planned: Planned) -> None:
    repo = planned.repo
    first = ops.claim(repo, planned.tasks[0].id)
    second = ops.claim(repo, planned.tasks[1].id)
    finish(planned, first, "app.py", "def greet():\n    return 'good morning'\n")
    ops.land(repo, planned.tasks[0].id)

    worktree = Path(second["worktree"])
    (worktree / "app.py").write_text("def greet():\n    return 'good evening'\n", encoding="utf-8")
    worker = worker_repo(second)
    record_decision(worker, worker.current_task())
    commit_work(worktree)
    with pytest.raises(subprocess.CalledProcessError):  # the merge stops on the conflict
        git(worktree, "merge", planned.track.branch, "-m", "update")
    with pytest.raises(Refused):
        ops.finish_done(worker)


MORNING = "def greet():\n    return 'good morning'\n"
EVENING = "def greet():\n    return 'good evening'\n"


def _race(
    planned: Planned,
    file: str = "app.py",
    first: str | bytes | None = MORNING,
    second: str | bytes | None = EVENING,
) -> None:
    """Two workers finish the same file from the same base; the first one lands."""
    repo = planned.repo
    one = ops.claim(repo, planned.tasks[0].id)
    two = ops.claim(repo, planned.tasks[1].id)
    finish(planned, one, file, first)
    finish(planned, two, file, second)
    ops.land(repo, planned.tasks[0].id)


def _conflict(planned: Planned) -> list[str]:
    """Land the late task of a race and return the files it conflicts in."""
    with pytest.raises(MergeConflict) as caught:
        ops.land(planned.repo, planned.tasks[1].id)
    return caught.value.files


def test_a_race_at_landing_is_resolved_by_the_lead(planned: Planned) -> None:
    repo, late = planned.repo, planned.tasks[1]
    _race(planned)
    assert _conflict(planned) == ["app.py"]
    assert ops.status(repo, repo.find_track(planned.track.full))["landing_in_progress"] == late.id

    (repo.root / "app.py").write_text("def greet():\n    return 'good morning and evening'\n", encoding="utf-8")
    result = ops.land(repo, late.id, resume=True, resolved=["app.py"])
    assert result["resolved_conflict"]
    assert repo.find_task(late.id).state == schema.DONE
    assert repo.git.is_clean()
    board = ops.status(repo, repo.find_track(planned.track.full))
    assert board["landing_conflicts"] == 1 and board["landing_in_progress"] is None


def test_the_board_says_stop_at_the_limit_and_counts_only_landings(planned: Planned) -> None:
    repo, late = with_local_config(planned.repo, "limits:\n  stop_after_troubled_landings: 2\n"), planned.tasks[1]
    _race(planned)
    _conflict(planned)
    (repo.root / "app.py").write_text("def greet():\n    return 'good day'\n", encoding="utf-8")
    ops.land(repo, late.id, resume=True, resolved=["app.py"])
    # the lead's own note uses the same words; it is not a second troubled landing
    ops.add_log(
        repo, repo.find_track(planned.track.full), f"land `{late.id}` as done after a resolved conflict: kept both"
    )
    board = ops.status(repo, repo.find_track(planned.track.full))
    assert board["troubled_landings"] == 1
    assert "STOP" not in cli._board_text(board)

    board.update(troubled_landings=2, rejected_commits=1)
    text = cli._board_text(board)
    assert "STOP: 2 landings did not go through at once (limit 2): 1 with a conflict, 1 with a rejected commit" in text


# --- a commit that the repo's hook rejects ----------------------------------------


def reject_commits(repo: Repo) -> Path:
    """Give the repo a commit hook that rejects every commit while the returned flag file exists."""
    flag = repo.root.parent / "reject-commits"
    hook = repo.git.common_dir() / "hooks" / "pre-commit"
    hook.parent.mkdir(exist_ok=True)
    hook.write_text(f'#!/bin/sh\nif [ -f "{flag}" ]; then echo "hook: bad format" >&2; exit 1; fi\n', encoding="utf-8")
    hook.chmod(0o755)
    fingerprint.record(repo)  # the hook is the developer's own, not something that crept in
    flag.touch()
    return flag


def _finished_task(planned: Planned) -> TaskRef:
    """One task, finished by its worker with a note for the track, ready to land."""
    task = planned.tasks[0]
    claim = ops.claim(planned.repo, task.id)
    worker = worker_repo(claim)
    current = worker.current_task()
    current.doc.set_section(schema.SEC_NOTES, "The formatter lives in app.py.")
    worker.save_task(current)
    finish(planned, claim, "app.py", MORNING)
    return task


def test_a_landing_whose_commit_is_rejected_can_be_continued(planned: Planned) -> None:
    repo, task = planned.repo, _finished_task(planned)
    flag = reject_commits(repo)
    with pytest.raises(CommitRejected) as caught:
        ops.land(repo, task.id, tokens=100)
    assert "hook: bad format" in caught.value.output and "--continue" in caught.value.next_step
    track = repo.find_track(planned.track.full)
    assert ops.status(repo, track)["landing_in_progress"] == task.id
    with pytest.raises(Refused):
        ops.land(repo, task.id)  # it is under way; it is continued or backed out, not started again

    flag.unlink()  # the lead fixed what the hook reported
    result = ops.land(repo, task.id, resume=True)
    assert result["attempts"] == 2 and not result["resolved_conflict"]
    assert repo.find_task(task.id).state == schema.DONE and repo.git.is_clean()
    # the notes and the log entry were written once, and the entry says what happened
    track = repo.find_track(planned.track.full)
    assert track.doc.section(schema.TSEC_NOTES).count("The formatter lives in app.py.") == 1
    entries = [line for line in track.log_path.read_text(encoding="utf-8").splitlines() if f"land `{task.id}`" in line]
    assert len(entries) == 1 and "as done after a rejected commit:" in entries[0]
    board = ops.status(repo, track)
    assert board["tokens"] == 100
    assert (board["troubled_landings"], board["rejected_commits"], board["landing_conflicts"]) == (1, 1, 0)


def test_the_commit_of_a_landing_is_tried_a_limited_number_of_times(planned: Planned) -> None:
    repo, task = planned.repo, _finished_task(planned)
    flag = reject_commits(repo)
    with pytest.raises(CommitRejected):
        ops.land(repo, task.id)
    with pytest.raises(CommitRejected) as caught:
        ops.land(repo, task.id, resume=True)
    assert "last attempt" in caught.value.next_step
    with pytest.raises(Refused) as refused:
        ops.land(repo, task.id, resume=True)
    assert "landing_attempts" in str(refused.value)

    flag.unlink()
    assert ops.land(repo, task.id, abort=True)["logged"]
    assert repo.git.is_clean() and repo.find_task(task.id).state == schema.CLAIMED
    board = ops.status(repo, repo.find_track(planned.track.full))
    assert board["landing_in_progress"] is None
    assert (board["troubled_landings"], board["rejected_commits"]) == (1, 1)


def test_backing_out_leaves_a_clean_tree_even_when_its_own_commit_is_rejected(planned: Planned) -> None:
    repo, task = planned.repo, _finished_task(planned)
    reject_commits(repo)
    head = repo.git.head()
    with pytest.raises(CommitRejected):
        ops.land(repo, task.id)
    assert not ops.land(repo, task.id, abort=True)["logged"]
    assert repo.git.is_clean() and repo.git.head() == head
    assert ops.status(repo, repo.find_track(planned.track.full))["landing_in_progress"] is None


def test_there_is_nothing_to_back_out_without_a_landing_in_progress(planned: Planned) -> None:
    with pytest.raises(Refused):
        ops.land(planned.repo, planned.tasks[0].id, abort=True)


def test_a_conflicted_file_must_be_named_as_resolved(planned: Planned) -> None:
    repo, late = planned.repo, planned.tasks[1]
    _race(planned)
    _conflict(planned)
    (repo.root / "app.py").write_text("def greet():\n    return 'good day'\n", encoding="utf-8")
    for names in ([], ["other.py"]):
        with pytest.raises(MergeConflict) as caught:
            ops.land(repo, late.id, resume=True, resolved=names)
        assert caught.value.files == ["app.py"] and "not named" in str(caught.value)
    assert ops.land(repo, late.id, resume=True, resolved=["./app.py"])["resolved_conflict"]


def test_a_named_file_that_still_has_markers_is_refused(planned: Planned) -> None:
    repo, late = planned.repo, planned.tasks[1]
    _race(planned)
    _conflict(planned)
    with pytest.raises(MergeConflict) as caught:
        ops.land(repo, late.id, resume=True, resolved=["app.py"])
    assert caught.value.files == ["app.py"] and "markers" in str(caught.value)
    # A file may hold such lines for its own reasons; then the lead says so.
    ops.land(repo, late.id, resume=True, resolved=["app.py"], allow_markers=True)
    assert "<<<<<<< " in (repo.root / "app.py").read_text(encoding="utf-8")


def test_a_conflict_in_a_file_with_a_non_ascii_name_is_not_taken_as_resolved(planned: Planned) -> None:
    # git quotes such a name ("caf\303\251.py") unless asked for the exact one.
    repo, late = planned.repo, planned.tasks[1]
    _race(planned, "café.py", "x = 1\n", "x = 2\n")
    assert _conflict(planned) == ["café.py"]
    with pytest.raises(MergeConflict) as caught:
        ops.land(repo, late.id, resume=True, resolved=["café.py"])
    assert caught.value.files == ["café.py"]

    (repo.root / "café.py").write_text("x = 3\n", encoding="utf-8")
    ops.land(repo, late.id, resume=True, resolved=["café.py"])
    assert (repo.root / "café.py").read_text(encoding="utf-8") == "x = 3\n"
    assert repo.git.is_clean()


def test_a_deleted_file_changed_by_the_late_task_does_not_come_back_unnoticed(planned: Planned) -> None:
    # git leaves the late task's version in place, with no markers in it.
    repo, late = planned.repo, planned.tasks[1]
    _race(planned, "app.py", None, EVENING)
    assert _conflict(planned) == ["app.py"]
    with pytest.raises(MergeConflict):
        ops.land(repo, late.id, resume=True)
    (repo.root / "app.py").unlink()  # what has landed stays: the file remains deleted
    ops.land(repo, late.id, resume=True, resolved=["app.py"])
    assert not (repo.root / "app.py").exists()
    assert repo.git.is_clean()


def test_a_binary_conflict_is_not_taken_as_resolved(planned: Planned) -> None:
    # git cannot put markers in a binary file; it leaves the landed version in place.
    repo, late = planned.repo, planned.tasks[1]
    _race(planned, "logo.bin", b"\x00\x01one", b"\x00\x01two")
    assert _conflict(planned) == ["logo.bin"]
    with pytest.raises(MergeConflict):
        ops.land(repo, late.id, resume=True)
    ops.land(repo, late.id, resume=True, resolved=["logo.bin"])
    assert (repo.root / "logo.bin").read_bytes() == b"\x00\x01one"
    assert repo.git.is_clean()


def test_the_conflict_report_says_what_each_side_did(planned: Planned) -> None:
    repo, landed, late = planned.repo, planned.tasks[0], planned.tasks[1]
    _race(planned)
    with pytest.raises(MergeConflict) as caught:
        ops.land(repo, late.id)
    report = ops.conflict_report(repo)
    assert caught.value.report == report["text"]
    assert report["task"] == late.id
    (file,) = report["files"]
    assert file["path"] == "app.py" and file["has_markers"]
    assert "changed on both sides" in file["kind"]
    # the lead learns which landed task to read, without working it out
    assert file["landed_by"] == [f"task {landed.id} ({landed.title}): {repo.relative(repo.find_task(landed.id).path)}"]
    assert "+    return 'good morning'" in file["landed_change"]
    assert "+    return 'good evening'" in file["incoming_change"]


def test_the_conflict_report_names_the_kinds_that_have_no_markers(planned: Planned) -> None:
    repo = planned.repo
    _race(planned, "app.py", None, EVENING)
    _conflict(planned)
    (file,) = ops.conflict_report(repo)["files"]
    assert not file["has_markers"]
    assert file["kind"].startswith("deleted on the integration branch, changed by the task")
    assert file["landed_change"] == "deleted the file"
    assert file["incoming_change"].startswith("changed the file:")


def test_the_conflict_report_of_a_binary_file(planned: Planned) -> None:
    _race(planned, "logo.bin", b"\x00\x01one", b"\x00\x01two")
    _conflict(planned)
    (file,) = ops.conflict_report(planned.repo)["files"]
    assert file["kind"].startswith("binary file") and not file["has_markers"]
    assert file["landed_change"] == file["incoming_change"] == "added the file (binary, nothing to show)"


def test_a_long_change_is_cut_short_in_the_conflict_report(planned: Planned) -> None:
    _race(planned, "long.txt", "".join(f"a{n}\n" for n in range(200)), "".join(f"b{n}\n" for n in range(200)))
    _conflict(planned)
    (file,) = ops.conflict_report(planned.repo)["files"]
    assert file["landed_change"].splitlines()[-1] == "... 161 more line(s)"


def test_there_is_no_conflict_report_without_a_landing_in_progress(planned: Planned) -> None:
    with pytest.raises(Refused):
        ops.conflict_report(planned.repo)


def test_a_conflicted_landing_can_be_backed_out(planned: Planned) -> None:
    repo, late = planned.repo, planned.tasks[1]
    _race(planned)
    with pytest.raises(MergeConflict):
        ops.land(repo, late.id)
    assert ops.land(repo, late.id, abort=True)["logged"]
    assert repo.git.is_clean()
    assert repo.find_task(late.id).state == schema.CLAIMED
    assert "good morning" in (repo.root / "app.py").read_text(encoding="utf-8")
    # a landing that was backed out did not go through either; the board counts it
    board = ops.status(repo, repo.find_track(planned.track.full))
    assert (board["troubled_landings"], board["landing_conflicts"]) == (1, 1)


# --- the other endings ------------------------------------------------------------


def test_await_discards_code_and_keeps_the_question(planned: Planned) -> None:
    repo, task = planned.repo, planned.tasks[0]
    claim = ops.claim(repo, task.id)
    worktree = Path(claim["worktree"])
    worker = worker_repo(claim)
    (worktree / "app.py").write_text("broken\n", encoding="utf-8")
    commit_work(worktree, "half done")
    (worktree / "scratch.py").write_text("x = 1\n", encoding="utf-8")
    with pytest.raises(Refused):
        ops.finish_await(worker)
    current = worker.current_task()
    current.doc.set_section(schema.SEC_QUESTIONS, "Formal or informal greeting?")
    worker.save_task(current)
    ops.finish_await(worker)
    ops.land(repo, task.id)

    landed = repo.find_task(task.id)
    assert landed.state == schema.AWAITING_INPUT
    assert "Formal or informal" in landed.doc.section(schema.SEC_QUESTIONS)
    assert "hello" in (repo.root / "app.py").read_text(encoding="utf-8")
    assert not (repo.root / "scratch.py").exists()


def test_answer_returns_the_task_to_backlog(planned: Planned) -> None:
    repo, task = planned.repo, planned.tasks[0]
    claim = ops.claim(repo, task.id)
    worker = worker_repo(claim)
    current = worker.current_task()
    current.doc.set_section(schema.SEC_QUESTIONS, "Formal or informal greeting?")
    worker.save_task(current)
    ops.finish_await(worker)
    ops.land(repo, task.id)

    ops.answer(repo, task.id, "Informal.")
    answered = repo.find_task(task.id)
    assert answered.state == schema.BACKLOG
    assert "Informal." in answered.doc.section(schema.SEC_QUESTIONS)
    assert any(item.task.id == task.id and item.ready for item in ops.survey(repo, repo.find_track(planned.track.full)))


def test_worker_drop_lands_as_dropped(planned: Planned) -> None:
    repo, task = planned.repo, planned.tasks[0]
    claim = ops.claim(repo, task.id)
    ops.finish_drop(worker_repo(claim), "already fixed elsewhere")
    ops.land(repo, task.id)
    dropped = repo.find_task(task.id)
    assert dropped.state == schema.DROPPED
    assert "already fixed elsewhere" in dropped.doc.section(schema.SEC_RESULT)


def test_a_discovered_task_rides_with_the_worker(planned: Planned) -> None:
    repo, task = planned.repo, planned.tasks[0]
    claim = ops.claim(repo, task.id)
    worker = worker_repo(claim)
    found = ops.create_task(worker, "Fix the typo", "bug", "focused", "greeting", discovered_during=task.id)
    fill(worker, found)
    finish(planned, claim, "app.py", "def greet():\n    return 'good morning'\n")
    ops.land(repo, task.id)
    discovered = repo.find_task(found.id)
    assert discovered.state == schema.BACKLOG
    assert discovered.doc.meta["discovered_during"] == task.id


def test_a_task_that_depends_on_an_unanswered_task_waits(repo: Repo) -> None:
    track = ops.create_track(repo, "Waiting", schema.KIND_CHANGE)
    track.doc.set_section(schema.TSEC_INTENT, "Wait.")
    track.doc.set_section(schema.TSEC_READY, "true")
    repo.save_track(track)
    base = ops.create_task(repo, "Base", "feature", "focused", "a", track=track)
    dependent = ops.create_task(repo, "Dependent", "feature", "focused", "b", track=track, depends_on=[base.id])
    free = ops.create_task(repo, "Free", "feature", "focused", "c", track=track)
    for task in (base, dependent, free):
        fill(repo, task)
    ops.plan_done(repo, track)
    ops.setup_done(repo, repo.find_track(track.full))

    claim = ops.claim(repo, base.id)
    worker = worker_repo(claim)
    current = worker.current_task()
    current.doc.set_section(schema.SEC_QUESTIONS, "Which way?")
    worker.save_task(current)
    ops.finish_await(worker)
    ops.land(repo, base.id)

    ready = {item.task.id for item in ops.survey(repo, repo.find_track(track.full)) if item.ready}
    assert ready == {free.id}


# --- limits -----------------------------------------------------------------------


def test_unclaim_returns_to_backlog_then_to_awaiting_input(planned: Planned) -> None:
    repo, task = planned.repo, planned.tasks[0]
    claim = ops.claim(repo, task.id)
    result = ops.unclaim(repo, task.id, "timeout")
    assert result["state"] == schema.BACKLOG
    assert result["kept"] is None  # the worker had made nothing
    assert not Path(claim["worktree"]).exists()
    assert not repo.git.branch_exists(claim["branch"])

    ops.claim(repo, task.id)
    assert ops.unclaim(repo, task.id, "timeout")["state"] == schema.AWAITING_INPUT
    unclaimed = repo.find_task(task.id)
    assert "timeout" in unclaimed.doc.section(schema.SEC_QUESTIONS)
    assert schema.claim_count(unclaimed.doc) == 2


# --- work that did not land is kept -----------------------------------------------


def test_unclaim_keeps_what_the_worker_made_committed_or_not(planned: Planned) -> None:
    repo, task = planned.repo, planned.tasks[0]
    claim = ops.claim(repo, task.id)
    worktree = Path(claim["worktree"])
    (worktree / "app.py").write_text(MORNING, encoding="utf-8")
    commit_work(worktree)
    (worktree / "app.py").write_text(EVENING, encoding="utf-8")  # changed again, not committed
    (worktree / "draft.py").write_text("DRAFT = 1\n", encoding="utf-8")  # new, never added

    kept = ops.unclaim(repo, task.id, "stalled", to=schema.AWAITING_INPUT)["kept"]
    assert kept == repo.kept_branch(task.id, 1)
    assert git(repo.root, "show", f"{kept}:app.py") + "\n" == EVENING
    assert git(repo.root, "show", f"{kept}:draft.py") == "DRAFT = 1"
    assert git(repo.root, "show", f"{kept}~1:app.py") + "\n" == MORNING  # the worker's own commit is under it
    # only the worktree and the task branch are gone, and nothing of it reached the integration branch
    assert not worktree.exists()
    assert not repo.git.branch_exists(claim["branch"])
    assert repo.git.is_clean()
    assert "good morning" not in (repo.root / "app.py").read_text(encoding="utf-8")
    # the developer finds the work from the task file: the branch, and the command that shows it
    question = repo.find_task(task.id).doc.section(schema.SEC_QUESTIONS)
    look = f"git diff {planned.track.branch}...{kept}"
    assert f"`{kept}`" in question and look in question
    assert "draft.py" in git(repo.root, *look.split()[1:], "--name-only")


def test_unclaim_keeps_the_branch_of_a_worker_whose_worktree_is_gone(planned: Planned) -> None:
    repo, task = planned.repo, planned.tasks[0]
    claim = ops.claim(repo, task.id)
    worktree = Path(claim["worktree"])
    (worktree / "app.py").write_text(MORNING, encoding="utf-8")
    commit_work(worktree)
    git(repo.root, "worktree", "remove", "--force", str(worktree))

    kept = ops.unclaim(repo, task.id, "worker lost")["kept"]
    assert git(repo.root, "show", f"{kept}:app.py") + "\n" == MORNING


def test_finished_work_is_kept_when_the_lead_gives_up_on_its_landing(planned: Planned) -> None:
    repo, late = planned.repo, planned.tasks[1]
    _race(planned)
    with pytest.raises(MergeConflict):
        ops.land(repo, late.id)
    ops.land(repo, late.id, abort=True)

    kept = ops.unclaim(repo, late.id, "conflicts with the intent of the other task", to=schema.AWAITING_INPUT)["kept"]
    assert git(repo.root, "show", f"{kept}:app.py") + "\n" == EVENING
    assert (repo.root / "app.py").read_text(encoding="utf-8") == MORNING


def test_each_attempt_is_kept_until_the_task_lands(planned: Planned) -> None:
    repo, task = planned.repo, planned.tasks[0]
    for attempt, text in ((1, MORNING), (2, EVENING)):
        claim = ops.claim(repo, task.id)
        (Path(claim["worktree"]) / "app.py").write_text(text, encoding="utf-8")
        to = schema.BACKLOG if attempt == 1 else schema.AWAITING_INPUT
        assert ops.unclaim(repo, task.id, "timeout", to=to)["kept"] == repo.kept_branch(task.id, attempt)
    assert len(repo.git.branches(repo.kept_branch(task.id))) == 2

    ops.answer(repo, task.id, "allow more time")
    repo = with_local_config(repo, "limits:\n  task_attempts: 3\n")
    finish(planned, ops.claim(repo, task.id), "app.py", MORNING)
    ops.land(repo, task.id)
    assert repo.git.branches(repo.kept_branch(task.id)) == []


def test_kept_work_goes_when_the_task_is_dropped(planned: Planned) -> None:
    repo, task = planned.repo, planned.tasks[0]
    claim = ops.claim(repo, task.id)
    (Path(claim["worktree"]) / "app.py").write_text(MORNING, encoding="utf-8")
    kept = ops.unclaim(repo, task.id, "timeout", to=schema.AWAITING_INPUT)["kept"]
    assert repo.git.branch_exists(kept)

    ops.lead_drop(repo, task.id, "not needed after all")
    assert not repo.git.branch_exists(kept)


def test_closing_a_track_reports_the_kept_work_that_remains(planned: Planned, capsys: pytest.CaptureFixture) -> None:
    repo, task = planned.repo, planned.tasks[0]
    claim = ops.claim(repo, task.id)
    (Path(claim["worktree"]) / "app.py").write_text(MORNING, encoding="utf-8")
    kept = ops.unclaim(repo, task.id, "timeout", to=schema.AWAITING_INPUT)["kept"]

    assert cli.main(["-C", str(repo.root), "track", "close"]) == 0
    printed = capsys.readouterr().out
    assert kept in printed and "git branch -D" in printed
    # closing only reports: the work exists nowhere else, so deleting it is the developer's call
    assert repo.git.branch_exists(kept)
    facts = ops.close_track(repo, repo.find_track(planned.track.full))
    assert facts["kept_work"] == [{"task": task.id, "state": schema.AWAITING_INPUT, "branch": kept}]


def test_check_reports_finished_lost_and_timed_out_workers(planned: Planned, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = planned.repo
    first = ops.claim(repo, planned.tasks[0].id)
    second = ops.claim(repo, planned.tasks[1].id)
    finish(planned, first, "app.py", "def greet():\n    return 'good morning'\n")
    verdicts = {item["task"]: item["verdict"] for item in ops.check_workers(repo, planned.track)}
    assert verdicts[planned.tasks[0].id] == "finished"
    assert verdicts[planned.tasks[1].id] in ("running", "progressing")

    git(repo.root, "worktree", "remove", "--force", second["worktree"])
    verdicts = {item["task"]: item["verdict"] for item in ops.check_workers(repo, planned.track)}
    assert verdicts[planned.tasks[1].id] == "lost"


def test_board_pauses_after_too_many_unfinished_tasks(planned: Planned) -> None:
    repo = with_local_config(planned.repo, "limits:\n  pause_after_unfinished: 1\n")
    assert "PAUSE" not in cli._board_text(ops.status(repo, repo.find_track(planned.track.full)))

    ops.lead_drop(repo, planned.tasks[0].id, "not needed")
    board = ops.status(repo, repo.find_track(planned.track.full))
    assert (board["unfinished"], board["pause_after_unfinished"]) == (1, 1)
    assert "PAUSE: 1 tasks are dropped or awaiting input (limit 1)" in cli._board_text(board)


# --- safety and closing -----------------------------------------------------------


def test_a_new_git_hook_stops_landing(planned: Planned) -> None:
    repo, task = planned.repo, planned.tasks[0]
    claim = ops.claim(repo, task.id)
    finish(planned, claim, "app.py", "def greet():\n    return 'good morning'\n")
    hook = repo.git.common_dir() / "hooks" / "pre-push"
    hook.parent.mkdir(exist_ok=True)
    hook.write_text("#!/bin/sh\necho changed\n", encoding="utf-8")
    assert fingerprint.differences(repo)
    with pytest.raises(Refused):
        ops.land(repo, task.id)
    ops.land(repo, task.id, accept_fingerprint=True)
    assert fingerprint.differences(repo) == []


def test_close_is_refused_while_tasks_are_claimed(planned: Planned) -> None:
    ops.claim(planned.repo, planned.tasks[0].id)
    with pytest.raises(Refused):
        ops.close_track(planned.repo, planned.repo.find_track(planned.track.full))


def test_close_commits_the_description_and_reports_the_facts(planned: Planned) -> None:
    repo = planned.repo
    for task in planned.tasks:
        ops.lead_drop(repo, task.id, "not needed")
    track = repo.find_track(planned.track.full)
    track.pr_path.write_text("# Greeting changes\n", encoding="utf-8")
    facts = ops.close_track(repo, track)
    assert facts["closed_at"] and facts["baseline_commit"] == track.doc.meta["baseline_commit"]
    assert facts["counts"][schema.DROPPED] == 2
    assert facts["kept_work"] == []
    assert repo.git.is_clean()
    assert repo.find_track(track.full).doc.meta["closed_at"]
