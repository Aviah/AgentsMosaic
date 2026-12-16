"""The task and track file formats: fields, headings, values, and validation."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

from . import SCHEMA_VERSION
from .document import Document

# --- states -----------------------------------------------------------------

BACKLOG = "backlog"
CLAIMED = "claimed"
AWAITING_INPUT = "awaiting_input"
DONE = "done"
DROPPED = "dropped"
STATES: Tuple[str, ...] = (BACKLOG, CLAIMED, AWAITING_INPUT, DONE, DROPPED)
WORKER_ENDINGS: Tuple[str, ...] = (DONE, AWAITING_INPUT, DROPPED)

TRANSITIONS: Dict[str, Tuple[str, ...]] = {
    BACKLOG: (CLAIMED, DROPPED),
    CLAIMED: (DONE, AWAITING_INPUT, DROPPED, BACKLOG),
    AWAITING_INPUT: (BACKLOG, DROPPED),
    DONE: (),
    DROPPED: (BACKLOG,),
}

# --- task -------------------------------------------------------------------

TASK_TYPES = ("bug", "feature", "improvement", "refactor", "docs", "test", "chore")
SCOPES = ("focused", "broad")
PRIORITIES = ("low", "normal", "high")

SEC_GOAL = "Goal"
SEC_CURRENT = "Current behavior"
SEC_CHANGE = "Planned change"
SEC_EXPECTED = "Expected outcome"
SEC_ALTERNATIVES = "Alternatives"
SEC_RATIONALE = "Rationale"
SEC_QUESTIONS = "Questions"
SEC_RESULT = "Result"
SEC_NOTES = "Notes for the track"

TASK_SECTIONS: Tuple[str, ...] = (
    SEC_GOAL,
    SEC_CURRENT,
    SEC_CHANGE,
    SEC_EXPECTED,
    SEC_ALTERNATIVES,
    SEC_RATIONALE,
    SEC_QUESTIONS,
    SEC_RESULT,
    SEC_NOTES,
)
TASK_REQUIRED_SECTIONS: Tuple[str, ...] = (SEC_GOAL, SEC_CURRENT, SEC_CHANGE, SEC_EXPECTED)

TASK_FIELDS: Tuple[str, ...] = (
    "schema",
    "id",
    "title",
    "type",
    "scope",
    "area",
    "track",
    "priority",
    "depends_on",
    "discovered_during",
    "rules",
    "selected_alternative",
    "history",
)

_ID = re.compile(r"^[a-z][a-z0-9]{3,11}$")
_SLUG = re.compile(r"^[a-z0-9_]+$")
_ALTERNATIVE = re.compile(r"^### +(a\d+)\s*:\s*(.+?)\s*$", re.MULTILINE)

# --- track ------------------------------------------------------------------

KIND_CHANGE = "change"
KIND_REFACTOR = "refactor"
KINDS = (KIND_CHANGE, KIND_REFACTOR)

TSEC_INTENT = "Intent"
TSEC_GUIDELINES = "Guidelines"
TSEC_CONSTRAINTS = "Constraints"
TSEC_LEGACY = "Legacy and shared"
TSEC_OLD_NEW = "Old to new"
TSEC_CUTOVER = "Cutover"
TSEC_SETUP = "Setup"
TSEC_READY = "Readiness checks"
TSEC_CHECKS = "Closing checks"
TSEC_MATERIAL = "Supporting material"
TSEC_RECOMMENDATION = "Recommendation"
TSEC_NOTES = "Notes"

TRACK_SECTIONS: Tuple[str, ...] = (
    TSEC_INTENT,
    TSEC_GUIDELINES,
    TSEC_CONSTRAINTS,
    TSEC_LEGACY,
    TSEC_OLD_NEW,
    TSEC_CUTOVER,
    TSEC_SETUP,
    TSEC_READY,
    TSEC_CHECKS,
    TSEC_MATERIAL,
    TSEC_RECOMMENDATION,
    TSEC_NOTES,
)
TRACK_REFACTOR_SECTIONS: Tuple[str, ...] = (TSEC_CONSTRAINTS, TSEC_LEGACY, TSEC_OLD_NEW, TSEC_CUTOVER)
# What a worker receives with its task, in this order.
TRACK_WORKER_SECTIONS: Tuple[str, ...] = (
    TSEC_GUIDELINES,
    TSEC_CONSTRAINTS,
    TSEC_LEGACY,
    TSEC_OLD_NEW,
    TSEC_CUTOVER,
    TSEC_NOTES,
)

TRACK_FIELDS: Tuple[str, ...] = (
    "schema",
    "id",
    "name",
    "kind",
    "branch",
    "baseline_commit",
    "specs_commit",
    "demanding",
    "alternatives",
    "first",
    "setup_done",
    "created_at",
    "closed_at",
)

DEMANDING_ALL = "all"


# --- helpers ----------------------------------------------------------------


def alternatives_of(task: Document) -> List[Tuple[str, str]]:
    """The alternatives written in a task, as (id, summary) pairs."""
    return _ALTERNATIVE.findall(task.sections.get(SEC_ALTERNATIVES, ""))


def claim_count(task: Document) -> int:
    return sum(1 for entry in history_of(task) if entry.get("state") == CLAIMED)


def history_of(task: Document) -> List[Dict[str, Any]]:
    history = task.meta.get("history")
    return history if isinstance(history, list) else []


def last_claim(task: Document) -> Optional[Dict[str, Any]]:
    for entry in reversed(history_of(task)):
        if entry.get("state") == CLAIMED:
            return entry
    return None


def task_filename(task_id: str, title: str) -> str:
    from .util import slugify

    return f"{task_id}_{slugify(title)}.md"


# --- validation -------------------------------------------------------------


def _is_str(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _is_id_list(value: Any) -> bool:
    return isinstance(value, list) and all(isinstance(item, str) and _ID.match(item) for item in value)


def validate_task(task: Document, state: Optional[str] = None) -> List[str]:
    """Problems with a task file. An empty list means it is valid.

    ``state`` is the folder the file is in; it adds the checks that belong to
    that state (a done task has its alternatives, and so on).
    """
    problems: List[str] = []
    meta = task.meta

    for key in meta:
        if key not in TASK_FIELDS:
            problems.append(f"unknown frontmatter field '{key}'")
    if meta.get("schema") != SCHEMA_VERSION:
        problems.append(f"'schema' must be {SCHEMA_VERSION}")
    if not (isinstance(meta.get("id"), str) and _ID.match(meta["id"])):
        problems.append("'id' must be a short lowercase id")
    if not _is_str(meta.get("title")):
        problems.append("'title' is required")
    if meta.get("type") not in TASK_TYPES:
        problems.append(f"'type' must be one of: {', '.join(TASK_TYPES)}")
    if meta.get("scope") not in SCOPES:
        problems.append(f"'scope' must be one of: {', '.join(SCOPES)}")
    if not (isinstance(meta.get("area"), str) and _SLUG.match(meta["area"])):
        problems.append("'area' must be a lowercase name with underscores, such as user_authentication")
    if not _is_str(meta.get("track")):
        problems.append("'track' is required")
    if meta.get("priority", "normal") not in PRIORITIES:
        problems.append(f"'priority' must be one of: {', '.join(PRIORITIES)}")
    if not _is_id_list(meta.get("depends_on", [])):
        problems.append("'depends_on' must be a list of task ids")
    discovered = meta.get("discovered_during")
    if discovered is not None and not (isinstance(discovered, str) and _ID.match(discovered)):
        problems.append("'discovered_during' must be a task id or null")
    rules = meta.get("rules", [])
    if not (isinstance(rules, list) and all(isinstance(item, str) for item in rules)):
        problems.append("'rules' must be a list of spec rule ids")
    if isinstance(meta.get("id"), str) and meta["id"] in (meta.get("depends_on") or []):
        problems.append("a task cannot depend on itself")

    history = meta.get("history")
    if not isinstance(history, list) or not history:
        problems.append("'history' must be a non-empty list")
    else:
        for index, entry in enumerate(history):
            if not isinstance(entry, dict):
                problems.append(f"history entry {index + 1} must be a mapping")
                continue
            if entry.get("state") not in STATES:
                problems.append(f"history entry {index + 1}: unknown state '{entry.get('state')}'")
            if not _is_str(entry.get("at")):
                problems.append(f"history entry {index + 1}: 'at' is required")
        if state and isinstance(history[-1], dict) and history[-1].get("state") != state:
            problems.append(
                f"the file is in '{state}' but its last history entry says '{history[-1].get('state')}'"
            )

    for name in task.sections:
        if name not in TASK_SECTIONS:
            problems.append(f"unknown heading '## {name}'")
    for name in TASK_SECTIONS:
        if name not in task.sections:
            problems.append(f"missing heading '## {name}'")
    for name in TASK_REQUIRED_SECTIONS:
        if name in task.sections and not task.section(name):
            problems.append(f"'## {name}' is empty")

    ids = [alt_id for alt_id, _ in alternatives_of(task)]
    if len(ids) != len(set(ids)):
        problems.append("two alternatives share the same id")
    selected = meta.get("selected_alternative")
    if selected is not None and selected not in ids:
        problems.append(f"'selected_alternative' is '{selected}', which is not one of the alternatives")

    if state == DONE:
        problems += done_gate(task, minimum=1, maximum=None)
    if state == AWAITING_INPUT and not task.section(SEC_QUESTIONS):
        problems.append("a task awaiting input needs its question under '## Questions'")
    if state == DROPPED and not task.section(SEC_RESULT):
        problems.append("a dropped task needs its reason under '## Result'")
    return problems


def done_gate(task: Document, minimum: int, maximum: Optional[int]) -> List[str]:
    """What must be in a task before it can be finished."""
    problems: List[str] = []
    recorded = [alt_id for alt_id, _summary in alternatives_of(task)]
    count = len(recorded)
    if count < minimum:
        problems.append(
            f"{count} alternative(s) recorded under '## Alternatives'; at least {minimum} required "
            "(each as a '### a1: summary' sub-heading)"
        )
    if maximum is not None and count > maximum:
        problems.append(f"{count} alternatives recorded; at most {maximum} allowed for this task")
    selected = task.meta.get("selected_alternative")
    if selected is None:
        problems.append("'selected_alternative' is not set")
    elif selected not in recorded:
        problems.append(
            f"'selected_alternative' is '{selected}', which is not one of the recorded alternatives"
            f" ({', '.join(recorded) or 'none'})"
        )
    if not task.section(SEC_RATIONALE):
        problems.append("'## Rationale' is empty: say why the selected alternative was chosen")
    if not task.section(SEC_RESULT):
        problems.append("'## Result' is empty: say what was actually done")
    return problems


def validate_track(track: Document) -> List[str]:
    problems: List[str] = []
    meta = track.meta

    for key in meta:
        if key not in TRACK_FIELDS:
            problems.append(f"unknown frontmatter field '{key}'")
    if meta.get("schema") != SCHEMA_VERSION:
        problems.append(f"'schema' must be {SCHEMA_VERSION}")
    if not (isinstance(meta.get("id"), str) and _ID.match(meta["id"])):
        problems.append("'id' must be a short lowercase id")
    if not (isinstance(meta.get("name"), str) and _SLUG.match(meta["name"])):
        problems.append("'name' must be a lowercase name with underscores")
    if meta.get("kind") not in KINDS:
        problems.append(f"'kind' must be one of: {', '.join(KINDS)}")
    if not _is_str(meta.get("branch")):
        problems.append("'branch' is required")
    if not _is_str(meta.get("baseline_commit")):
        problems.append("'baseline_commit' is required")
    specs_commit = meta.get("specs_commit")
    if specs_commit is not None and not _is_str(specs_commit):
        problems.append("'specs_commit' must be a commit id or null")

    demanding = meta.get("demanding", [])
    if demanding != DEMANDING_ALL and not _is_id_list(demanding):
        problems.append("'demanding' must be 'all' or a list of task ids")
    if not _is_id_list(meta.get("first", [])):
        problems.append("'first' must be a list of task ids")

    alternatives = meta.get("alternatives")
    if alternatives is not None:
        ok = (
            isinstance(alternatives, dict)
            and isinstance(alternatives.get("min"), int)
            and isinstance(alternatives.get("max"), int)
            and 1 <= alternatives["min"] <= alternatives["max"]
        )
        if not ok:
            problems.append("'alternatives' must have whole numbers 'min' and 'max', with min <= max")
    if not isinstance(meta.get("setup_done", False), bool):
        problems.append("'setup_done' must be true or false")

    for name in track.sections:
        if name not in TRACK_SECTIONS:
            problems.append(f"unknown heading '## {name}'")
    if not track.section(TSEC_INTENT):
        problems.append("'## Intent' is required")
    if meta.get("kind") == KIND_REFACTOR and not track.section(TSEC_CONSTRAINTS):
        problems.append("a refactor track needs '## Constraints': what must not change and what must not be used")
    return problems
