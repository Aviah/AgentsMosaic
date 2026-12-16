"""The shell launcher ``bin/agentsmosaic``, run against a stand-in for uv."""

import os
import subprocess
from pathlib import Path

import pytest

LAUNCHER = Path(__file__).resolve().parents[1] / "bin" / "agentsmosaic"

# Stands in for uv: `uv run ...` and `uv python find ...` exit with the codes the test sets.
FAKE_UV = """#!/bin/sh
if [ "$1" = "python" ]; then
    exit "${FAKE_UV_FIND_STATUS:-0}"
fi
if [ "${FAKE_UV_RUN_STATUS:-0}" -ne 0 ]; then
    echo "error: No interpreter found for Python 3.14" >&2
fi
exit "${FAKE_UV_RUN_STATUS:-0}"
"""

NO_PYTHON = {"FAKE_UV_RUN_STATUS": "2", "FAKE_UV_FIND_STATUS": "2"}


@pytest.fixture
def launch(tmp_path: Path):
    """Run the launcher with the stand-in uv first on the PATH."""
    fake = tmp_path / "bin" / "uv"
    fake.parent.mkdir()
    fake.write_text(FAKE_UV, encoding="utf-8")
    fake.chmod(0o755)

    def run(*args: str, **env: str) -> subprocess.CompletedProcess[str]:
        environment = {"PATH": f"{fake.parent}{os.pathsep}/usr/bin{os.pathsep}/bin", "HOME": str(tmp_path), **env}
        return subprocess.run([str(LAUNCHER), *args], env=environment, capture_output=True, text=True, input="{}")

    return run


@pytest.mark.parametrize("event", ["pre-tool-use", "subagent-stop"])
def test_a_hook_that_cannot_start_does_not_block_and_stays_silent(launch, event: str) -> None:
    # uv exits with 2 when Python is missing, and Claude Code reads 2 from a hook as "block".
    result = launch("hook", event, **NO_PYTHON)
    assert result.returncode == 0
    assert "agentsmosaic" not in result.stderr


def test_the_session_start_hook_reports_it_without_blocking(launch) -> None:
    result = launch("hook", "session-start", **NO_PYTHON)
    assert result.returncode == 1
    assert "could not run" in result.stderr and "uv python install 3.14" in result.stderr


def test_a_hook_that_starts_exits_with_zero(launch) -> None:
    result = launch("hook", "session-start")
    assert result.returncode == 0 and result.stderr == ""


def test_a_command_that_cannot_start_says_what_is_needed(launch) -> None:
    result = launch("status", **NO_PYTHON)
    assert result.returncode == 2
    assert "could not start" in result.stderr and "uv python install 3.14" in result.stderr


def test_the_tools_own_exit_codes_pass_through_without_the_hint(launch) -> None:
    # The tool exits with 2 for its own reasons too; Python is present here.
    refused = launch("status", FAKE_UV_RUN_STATUS="2")
    assert refused.returncode == 2 and "could not start" not in refused.stderr
    conflict = launch("land", "abc", FAKE_UV_RUN_STATUS="3")
    assert conflict.returncode == 3 and "could not start" not in conflict.stderr
