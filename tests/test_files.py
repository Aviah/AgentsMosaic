"""The file format, the schema rules and the configuration. No git needed."""

from __future__ import annotations

from pathlib import Path

import pytest

from agentsmosaic import SCHEMA_VERSION, config, schema, util
from agentsmosaic.document import Document, parse, render, split_sections
from agentsmosaic.errors import MosaicError


def make_task(**meta: object) -> Document:
    base = {
        "schema": SCHEMA_VERSION,
        "id": "abcd1234",
        "title": "Fix the message",
        "type": "bug",
        "scope": "focused",
        "area": "login",
        "track": "tabc_login",
        "priority": "normal",
        "depends_on": [],
        "discovered_during": None,
        "rules": [],
        "selected_alternative": None,
        "history": [{"state": "backlog", "at": util.now_iso()}],
    }
    base.update(meta)
    doc = Document(meta=base, sections={name: "" for name in schema.TASK_SECTIONS})
    for name in schema.TASK_REQUIRED_SECTIONS:
        doc.set_section(name, "Text.")
    return doc


# --- document ---------------------------------------------------------------------


def test_round_trip_keeps_meta_and_sections() -> None:
    doc = make_task(depends_on=["k3m8z1q4"])
    again = parse(render(doc))
    assert again.meta == doc.meta
    assert again.sections == doc.sections


def test_frontmatter_is_block_style_yaml() -> None:
    text = render(make_task(depends_on=["k3m8z1q4"]))
    assert text.startswith("---\n")
    frontmatter = text.split("---\n")[1]
    assert "{" not in frontmatter and "[k3m8z1q4]" not in frontmatter
    assert "- k3m8z1q4" in frontmatter


def test_headings_inside_code_fences_are_not_sections() -> None:
    body = "## Goal\n\ntext\n\n```\n## Not a heading\n```\n\n## Result\n\ndone\n"
    _, sections = split_sections(body)
    assert list(sections) == ["Goal", "Result"]
    assert "## Not a heading" in sections["Goal"]


def test_duplicate_heading_is_rejected() -> None:
    with pytest.raises(MosaicError):
        split_sections("## Goal\n\na\n\n## Goal\n\nb\n")


def test_missing_frontmatter_is_rejected() -> None:
    with pytest.raises(MosaicError):
        parse("## Goal\n\nno frontmatter\n")


def test_append_to_section_separates_entries() -> None:
    doc = make_task()
    doc.append_to_section(schema.SEC_QUESTIONS, "First.")
    doc.append_to_section(schema.SEC_QUESTIONS, "Second.")
    assert doc.section(schema.SEC_QUESTIONS) == "First.\n\nSecond."


# --- task rules -------------------------------------------------------------------


def test_valid_task_has_no_problems() -> None:
    assert schema.validate_task(make_task(), schema.BACKLOG) == []


@pytest.mark.parametrize(
    "field, value",
    [("type", "epic"), ("scope", "huge"), ("priority", "urgent"), ("id", "Bad Id"), ("depends_on", "abcd1234")],
)
def test_bad_field_values_are_reported(field: str, value: object) -> None:
    assert schema.validate_task(make_task(**{field: value}), schema.BACKLOG)


def test_unknown_field_and_heading_are_reported() -> None:
    doc = make_task(model="opus")
    doc.sections["Extra"] = "text"
    problems = " ".join(schema.validate_task(doc, schema.BACKLOG))
    assert "model" in problems and "Extra" in problems


def test_empty_required_section_is_reported() -> None:
    doc = make_task()
    doc.set_section(schema.SEC_GOAL, "")
    assert any("Goal" in problem for problem in schema.validate_task(doc, schema.BACKLOG))


def test_alternatives_are_read_from_sub_headings() -> None:
    doc = make_task()
    doc.set_section(schema.SEC_ALTERNATIVES, "### a1: keep it\nx\n\n### a2: replace it\ny")
    assert schema.alternatives_of(doc) == [("a1", "keep it"), ("a2", "replace it")]


def test_done_gate_lists_everything_missing() -> None:
    problems = " ".join(schema.done_gate(make_task(), 2, 2))
    assert "alternative" in problems and "Rationale" in problems and "Result" in problems


def test_done_gate_passes_and_checks_the_selection() -> None:
    doc = make_task(selected_alternative="a1")
    doc.set_section(schema.SEC_ALTERNATIVES, "### a1: one\nx\n\n### a2: two\ny")
    doc.set_section(schema.SEC_RATIONALE, "Simplest.")
    doc.set_section(schema.SEC_RESULT, "Done.")
    assert schema.done_gate(doc, 2, 4) == []
    doc.meta["selected_alternative"] = "a9"
    assert schema.done_gate(doc, 2, 4)


def test_done_gate_enforces_the_range() -> None:
    doc = make_task(selected_alternative="a1")
    doc.set_section(schema.SEC_ALTERNATIVES, "### a1: one\nx")
    doc.set_section(schema.SEC_RATIONALE, "Only one.")
    doc.set_section(schema.SEC_RESULT, "Done.")
    assert schema.done_gate(doc, 2, 4)


def test_transitions() -> None:
    assert schema.CLAIMED in schema.TRANSITIONS[schema.BACKLOG]
    assert schema.DONE not in schema.TRANSITIONS[schema.BACKLOG]
    assert schema.TRANSITIONS[schema.DONE] == ()


# --- track rules ------------------------------------------------------------------


def make_track(kind: str = "change", **meta: object) -> Document:
    base = {
        "schema": SCHEMA_VERSION,
        "id": "tabc",
        "name": "login",
        "kind": kind,
        "branch": "mosaic/tabc_login",
        "baseline_commit": "0123456789ab",
        "specs_commit": None,
        "demanding": [],
        "alternatives": None,
        "first": [],
        "setup_done": False,
        "created_at": util.now_iso(),
        "closed_at": None,
    }
    base.update(meta)
    doc = Document(meta=base, sections={name: "" for name in schema.TRACK_SECTIONS})
    doc.set_section(schema.TSEC_INTENT, "Fix login.")
    return doc


def test_valid_track_has_no_problems() -> None:
    assert schema.validate_track(make_track()) == []


def test_refactor_track_needs_constraints() -> None:
    assert schema.validate_track(make_track(kind="refactor"))
    doc = make_track(kind="refactor")
    doc.set_section(schema.TSEC_CONSTRAINTS, "The API must not change.")
    assert schema.validate_track(doc) == []


@pytest.mark.parametrize(
    "field, value",
    [("demanding", "some"), ("first", "abcd1234"), ("alternatives", {"min": 3, "max": 2}), ("kind", "rebase")],
)
def test_bad_track_values_are_reported(field: str, value: object) -> None:
    assert schema.validate_track(make_track(**{field: value}))


def test_demanding_all_is_accepted() -> None:
    assert schema.validate_track(make_track(demanding="all")) == []


# --- configuration ----------------------------------------------------------------


def test_defaults_are_valid() -> None:
    assert config.validate(config.DEFAULTS) == []


def test_default_file_text_is_valid(tmp_path: Path) -> None:
    (tmp_path / config.PROJECT_FILE).write_text(config.DEFAULT_FILE_TEXT, encoding="utf-8")
    loaded = config.load(tmp_path)
    assert loaded.limit("parallel_workers") == config.DEFAULTS["limits"]["parallel_workers"]


def test_local_file_overrides_project_file(tmp_path: Path) -> None:
    (tmp_path / config.PROJECT_FILE).write_text("limits:\n  parallel_workers: 2\n", encoding="utf-8")
    (tmp_path / config.LOCAL_FILE).write_text("limits:\n  parallel_workers: 6\n", encoding="utf-8")
    loaded = config.load(tmp_path)
    assert loaded.limit("parallel_workers") == 6
    assert loaded.limit("task_attempts") == config.DEFAULTS["limits"]["task_attempts"]


def test_unknown_key_and_bad_value_are_rejected(tmp_path: Path) -> None:
    (tmp_path / config.PROJECT_FILE).write_text("limit:\n  parallel_workers: 2\n", encoding="utf-8")
    with pytest.raises(MosaicError):
        config.load(tmp_path)
    (tmp_path / config.PROJECT_FILE).write_text("limits:\n  parallel_workers: 0\n", encoding="utf-8")
    with pytest.raises(MosaicError):
        config.load(tmp_path)


def test_track_range_is_clamped_to_the_limits() -> None:
    loaded = config.Config(config.DEFAULTS)
    assert loaded.alternatives_range("focused") == (2, 2, False)
    assert loaded.alternatives_range("broad") == (2, 4, False)
    assert loaded.alternatives_range("focused", {"min": 3, "max": 9}) == (3, 4, True)


# --- small helpers ----------------------------------------------------------------


def test_slugify_and_ids() -> None:
    assert util.slugify("Fix: the Login-message!") == "fix_the_login_message"
    assert len(util.slugify("word " * 30)) <= 40
    for _ in range(50):
        assert schema._ID.match(util.new_id(8))


def test_clock_can_be_fixed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AGENTSMOSAIC_NOW", "2026-01-02T03:04:05Z")
    assert util.now_iso() == "2026-01-02T03:04:05Z"
    assert util.minutes_between("2026-01-02T02:04:05Z", util.now()) == 60
