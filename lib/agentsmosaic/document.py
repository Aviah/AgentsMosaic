"""Markdown files with YAML frontmatter and a body of level-two sections.

A document is ``---`` fenced YAML frontmatter followed by a body. The body is a
sequence of ``## Heading`` sections. Both task files and track files use this
shape; what the fields and headings must be is decided in ``schema.py``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any, Dict, List, Tuple

from .errors import MosaicError
from .util import to_iso

try:  # the bundled copy, shipped with the plugin
    from ._vendor import yaml  # type: ignore[attr-defined]
except ImportError:  # pragma: no cover - development fallback
    try:
        import yaml  # type: ignore[no-redef]
    except ImportError as exc:  # pragma: no cover
        raise MosaicError(
            "PyYAML is missing. The plugin ships it under lib/agentsmosaic/_vendor/yaml; "
            "see that folder's README."
        ) from exc

_FENCE = "---"
_HEADING = re.compile(r"^## +(.+?)\s*$")
_CODE_FENCE = re.compile(r"^(```|~~~)")


@dataclass
class Document:
    """Frontmatter plus ordered body sections."""

    meta: Dict[str, Any] = field(default_factory=dict)
    sections: Dict[str, str] = field(default_factory=dict)
    preamble: str = ""

    def section(self, name: str) -> str:
        return self.sections.get(name, "").strip()

    def set_section(self, name: str, text: str) -> None:
        self.sections[name] = text.strip()

    def append_to_section(self, name: str, text: str) -> None:
        current = self.section(name)
        self.sections[name] = (current + "\n\n" + text.strip()).strip() if current else text.strip()


def _plain(value: Any) -> Any:
    """Turn YAML-native dates into ISO strings so the data is JSON-safe."""
    if isinstance(value, datetime):
        return to_iso(value)
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(key): _plain(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_plain(item) for item in value]
    return value


def split_frontmatter(text: str) -> Tuple[Dict[str, Any], str]:
    """Split a file's text into its frontmatter mapping and its body."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != _FENCE:
        raise MosaicError("the file does not start with a '---' frontmatter fence")
    for index in range(1, len(lines)):
        if lines[index].strip() == _FENCE:
            raw = "\n".join(lines[1:index])
            body = "\n".join(lines[index + 1 :])
            break
    else:
        raise MosaicError("the frontmatter has no closing '---' fence")
    try:
        loaded = yaml.safe_load(raw) if raw.strip() else {}
    except yaml.YAMLError as exc:
        raise MosaicError(f"the frontmatter is not valid YAML: {exc}") from exc
    if not isinstance(loaded, dict):
        raise MosaicError("the frontmatter must be a mapping of keys to values")
    return _plain(loaded), body


def split_sections(body: str) -> Tuple[str, Dict[str, str]]:
    """Split a body into the text before the first heading and its sections."""
    preamble: List[str] = []
    sections: Dict[str, List[str]] = {}
    current: List[str] = preamble
    in_code = False
    for line in body.splitlines():
        if _CODE_FENCE.match(line.strip()):
            in_code = not in_code
        match = None if in_code else _HEADING.match(line)
        if match:
            name = match.group(1)
            if name in sections:
                raise MosaicError(f"the heading '## {name}' appears more than once")
            sections[name] = []
            current = sections[name]
        else:
            current.append(line)
    return (
        "\n".join(preamble).strip(),
        {name: "\n".join(lines).strip() for name, lines in sections.items()},
    )


def parse(text: str) -> Document:
    meta, body = split_frontmatter(text)
    preamble, sections = split_sections(body)
    return Document(meta=meta, sections=sections, preamble=preamble)


def render(document: Document) -> str:
    """Write a document back out: block-style YAML, then the sections in order."""
    front = yaml.safe_dump(
        document.meta,
        default_flow_style=False,
        sort_keys=False,
        allow_unicode=True,
        width=100,
    )
    parts = [_FENCE, front.rstrip("\n"), _FENCE, ""]
    if document.preamble:
        parts += [document.preamble, ""]
    for name, text in document.sections.items():
        parts.append(f"## {name}")
        parts.append("")
        if text.strip():
            parts.append(text.strip())
            parts.append("")
    return "\n".join(parts).rstrip("\n") + "\n"


def load(path: Path) -> Document:
    try:
        return parse(path.read_text(encoding="utf-8"))
    except MosaicError as exc:
        raise MosaicError(f"{path}: {exc}") from exc


def save(path: Path, document: Document) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render(document), encoding="utf-8")


def load_yaml_file(path: Path) -> Dict[str, Any]:
    """Read a plain YAML file (the config) as a mapping."""
    try:
        loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise MosaicError(f"{path}: not valid YAML: {exc}") from exc
    if loaded is None:
        return {}
    if not isinstance(loaded, dict):
        raise MosaicError(f"{path}: must be a mapping of keys to values")
    return _plain(loaded)


def dump_yaml(data: Dict[str, Any]) -> str:
    return yaml.safe_dump(data, default_flow_style=False, sort_keys=False, allow_unicode=True)
