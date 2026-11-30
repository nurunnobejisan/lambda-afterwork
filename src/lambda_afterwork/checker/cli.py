"""``lambda-afterwork check`` command line interface."""

from __future__ import annotations

import argparse
import fnmatch
import json
import sys
from pathlib import Path
from typing import List, Optional, Sequence

from .rules import Finding, check_source

SKIPPED_DIR_PARTS = {".git", ".venv", ".venv312", "__pycache__"}


def missing_paths(paths: Sequence[str]) -> List[str]:
    """Return inputs that are neither a file nor a directory."""
    return [raw for raw in paths if not Path(raw).exists()]


def _excluded(path: Path, patterns: Sequence[str]) -> bool:
    return any(
        fnmatch.fnmatch(path.name, pattern) or fnmatch.fnmatch(path.as_posix(), pattern)
        for pattern in patterns
    )


def collect_paths(paths: Sequence[str], excludes: Sequence[str] = ()) -> List[Path]:
    collected: List[Path] = []
    for raw in paths:
        path = Path(raw)
        if path.is_file():
            if not _excluded(path, excludes):
                collected.append(path)
            continue
        if path.is_dir():
            for candidate in sorted(path.rglob("*.py")):
                if any(part in SKIPPED_DIR_PARTS for part in candidate.parts):
                    continue
                if _excluded(candidate, excludes):
                    continue
                collected.append(candidate)
    return collected


def check_paths(
    paths: Sequence[str], globs: Sequence[str] = (), excludes: Sequence[str] = ()
) -> List[Finding]:
    findings: List[Finding] = []
    for path in collect_paths(paths, excludes):
        try:
            source = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        findings.extend(check_source(source, str(path), globs))
    return sorted(findings, key=lambda finding: (finding.path, finding.line, finding.col))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="lambda-afterwork")
    subparsers = parser.add_subparsers(dest="command", required=True)
    check = subparsers.add_parser("check", help="flag patterns that lose after-response work")
    check.add_argument("paths", nargs="+", help="files or directories to scan")
    check.add_argument("--json", action="store_true", help="emit JSON instead of text")
    check.add_argument(
        "--format",
        choices=("text", "json", "github"),
        default="text",
        help="output format (text, json, or github annotations)",
    )
    check.add_argument(
        "--glob",
        action="append",
        default=[],
        help="treat matching files as Lambda code (repeatable)",
    )
    check.add_argument(
        "--exclude",
        action="append",
        default=[],
        help="skip matching file names or paths (repeatable)",
    )
    check.add_argument("--quiet", action="store_true", help="suppress clean summaries")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    absent = missing_paths(args.paths)
    if absent:
        print("error: path not found: " + ", ".join(absent), file=sys.stderr)
        return 2

    findings = check_paths(args.paths, args.glob, args.exclude)
    fmt = "json" if args.json else args.format

    if fmt == "json":
        print(json.dumps([finding.as_dict() for finding in findings], indent=2))
    elif fmt == "github":
        for finding in findings:
            print(
                "::warning file={0},line={1},col={2},title={3}::{3}: {4}".format(
                    finding.path,
                    finding.line,
                    finding.col + 1,
                    finding.code,
                    finding.message,
                )
            )
    elif findings:
        for finding in findings:
            print("{0}:{1}:{2}: {3}: {4}".format(
                finding.path, finding.line, finding.col, finding.code, finding.message
            ))
    elif not args.quiet:
        print("no afterwork findings")

    return 1 if findings else 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
