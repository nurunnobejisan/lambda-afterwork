"""Flake8 plugin exposing AW001-AW004 under the ``AW`` prefix."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Iterator, List, Optional, Sequence, Tuple

from .rules import Finding, check_source


class AWChecker:
    name = "lambda-afterwork"
    version = "0.1.0"

    def __init__(
        self,
        tree: Any,
        filename: str = "(none)",
        lines: Optional[Sequence[str]] = None,
    ) -> None:
        if lines is None:
            path = Path(filename)
            try:
                lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
            except (OSError, UnicodeDecodeError):
                lines = []
        source = "".join(lines)
        self.findings: List[Finding] = check_source(source, filename)

    def run(self) -> Iterator[Tuple[int, int, str, Any]]:
        for finding in self.findings:
            # Flake8 derives the violation code from the first word of the
            # message, so --select AW / --ignore AW001 only work with a prefix.
            yield (
                finding.line,
                finding.col + 1,
                "{0} {1}".format(finding.code, finding.message),
                type(self),
            )
