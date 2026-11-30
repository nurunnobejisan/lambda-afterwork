"""Tests for checker CLI usage errors, exclusions and output modes."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from lambda_afterwork.checker.cli import (
    check_paths,
    collect_paths,
    main,
    missing_paths,
)

LAMBDA_SOURCE = """\
import asyncio
from mangum import Mangum

def handler(event, context):
    asyncio.create_task(work())
    return {"ok": True}
"""

CLEAN_SOURCE = """\
def handler(event, context):
    return {"ok": True}
"""


def _write(tmp_path: Path, name: str, source: str) -> Path:
    path = tmp_path / name
    path.write_text(source, encoding="utf-8")
    return path


def test_missing_paths_reports_usage_error(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["check", "does-not-exist.py"]) == 2
    assert "path not found" in capsys.readouterr().err


def test_missing_paths_helper(tmp_path: Path) -> None:
    existing = _write(tmp_path, "handler.py", CLEAN_SOURCE)
    assert missing_paths([str(existing), str(tmp_path / "nope.py")]) == [str(tmp_path / "nope.py")]


def test_clean_file_returns_zero(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    path = _write(tmp_path, "handler.py", CLEAN_SOURCE)
    assert main(["check", str(path)]) == 0
    assert "no afterwork findings" in capsys.readouterr().out


def test_finding_returns_one(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    path = _write(tmp_path, "handler.py", LAMBDA_SOURCE)
    assert main(["check", str(path)]) == 1
    assert "AW001" in capsys.readouterr().out


def test_json_output_is_parseable(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    path = _write(tmp_path, "handler.py", LAMBDA_SOURCE)
    assert main(["check", str(path), "--json"]) == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload and payload[0]["code"] == "AW001"


def test_exclude_skips_matching_file(tmp_path: Path) -> None:
    bad = _write(tmp_path, "handler.py", LAMBDA_SOURCE)
    assert check_paths([str(tmp_path)])  # sanity: found without exclusion
    assert check_paths([str(tmp_path)], excludes=[bad.name]) == []


def test_exclude_accepts_path_glob(tmp_path: Path) -> None:
    _write(tmp_path, "handler.py", LAMBDA_SOURCE)
    assert check_paths([str(tmp_path)], excludes=["*/handler.py"]) == []


def test_collect_paths_ignores_virtualenvs(tmp_path: Path) -> None:
    (tmp_path / ".venv").mkdir()
    _write(tmp_path / ".venv", "handler.py", LAMBDA_SOURCE)
    assert collect_paths([str(tmp_path)]) == []
