"""Small helpers: time, ids, slugs."""

from __future__ import annotations

import os
import re
import secrets
from datetime import datetime, timezone

_ID_ALPHABET = "abcdefghijklmnopqrstuvwxyz0123456789"
_ISO_FORMAT = "%Y-%m-%dT%H:%M:%SZ"


def now() -> datetime:
    """Current UTC time. ``AGENTSMOSAIC_NOW`` (ISO 8601) overrides it, for tests."""
    override = os.environ.get("AGENTSMOSAIC_NOW")
    if override:
        return parse_iso(override)
    return datetime.now(timezone.utc).replace(microsecond=0)


def now_iso() -> str:
    return to_iso(now())


def to_iso(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).strftime(_ISO_FORMAT)


def parse_iso(value: str) -> datetime:
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def minutes_between(start_iso: str, end: datetime) -> float:
    return (end - parse_iso(start_iso)).total_seconds() / 60.0


def new_id(length: int) -> str:
    """A random lowercase id. The first character is always a letter."""
    first = secrets.choice(_ID_ALPHABET[:26])
    rest = "".join(secrets.choice(_ID_ALPHABET) for _ in range(length - 1))
    return first + rest


def slugify(text: str, max_length: int = 40) -> str:
    """Lowercase words joined by underscores, cut at a word boundary."""
    words = re.findall(r"[a-z0-9]+", text.lower())
    slug = ""
    for word in words:
        candidate = word if not slug else slug + "_" + word
        if len(candidate) > max_length:
            break
        slug = candidate
    if not slug:
        slug = "".join(words)[:max_length]
    return slug or "untitled"
