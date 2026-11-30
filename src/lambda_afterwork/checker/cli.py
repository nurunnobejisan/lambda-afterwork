"""``lambda-afterwork check`` command line interface."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import List, Optional, Sequence

from .rules import Finding, check_source


def collect_paths(paths: Sequence[str]) -> List[Path]:
    collected: List[Path] = []
    for raw in paths:
        path = Path(raw)
        if path.is_file():
            collected.append(path)
            continue
        if path.is_dir():
            for candidate in sorted(path.rglob("*.py")):
                skipped = {".git", ".venv", ".venv312", "__pycache__"}
                if any(part in skipped for part in candidate.parts):
                    continue
                collected.append(candidate)
    return collected


def check_paths(paths: Sequence[str], globs: Sequence[str] = ()) -> List[Finding]:
    findings: List[Finding] = []
    for path in collect_paths(paths):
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
    check.add_argument("--quiet", action="store_true", help="suppress clean summaries")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    findings = check_paths(args.paths, args.glob)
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
