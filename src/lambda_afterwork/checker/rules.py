"""AW001-AW004 rules, scoped to modules that look like Lambda code."""

from __future__ import annotations

import ast
import fnmatch
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterator, List, Optional, Sequence, Set

MESSAGES: Dict[str, str] = {
    "AW001": (
        "fire-and-forget create_task was lost in the local fake; "
        "await the task or use defer() for best-effort work"
    ),
    "AW002": (
        "thread froze until the next invocation in the local fake "
        "(daemon=True makes it worse); use defer() or SQS"
    ),
    "AW003": (
        "BackgroundTasks run before the Lambda response is returned; "
        "this adds latency, it does not defer work."
    ),
    "AW004": (
        "executor.submit() result was not waited for; work may be frozen or "
        "lost; use defer() or wait for the result"
    ),
}


@dataclass(frozen=True)
class Finding:
    code: str
    message: str
    path: str
    line: int
    col: int

    def as_dict(self) -> Dict[str, object]:
        return {
            "code": self.code,
            "message": self.message,
            "path": self.path,
            "line": self.line,
            "col": self.col,
        }


def _dotted_name(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        base = _dotted_name(node.value)
        return base + "." + node.attr if base else node.attr
    return ""


def _is_lambda_module(tree: ast.Module, path: str, globs: Sequence[str]) -> bool:
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            if any(alias.name == "mangum" for alias in node.names):
                return True
        if isinstance(node, ast.ImportFrom) and node.module == "mangum":
            return True
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if node.name in ("handler", "lambda_handler"):
                return True

    name = Path(path).name
    return any(
        fnmatch.fnmatch(name, pattern) or fnmatch.fnmatch(path, pattern) for pattern in globs
    )


_NOQA_RE = re.compile(r"#\s*noqa(?::\s*([A-Za-z0-9_,\s]+))?")


def _suppressed(lines: Sequence[str], line: int, code: str) -> bool:
    for index in (line - 1, line - 2):
        if index < 0 or index >= len(lines):
            continue
        text = lines[index]
        if "afterwork: ignore[{0}]".format(code) in text:
            return True
        if "afterwork: ignore[ALL]" in text:
            return True
        if index == line - 1:
            match = _NOQA_RE.search(text)
            if match is not None:
                codes_raw = match.group(1)
                if codes_raw is None:
                    return True
                codes = {c.strip() for c in codes_raw.split(",") if c.strip()}
                if code in codes:
                    return True
    return False


def _walk_no_nested(node: ast.AST) -> Iterator[ast.AST]:
    for child in ast.iter_child_nodes(node):
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            continue
        yield child
        yield from _walk_no_nested(child)


def _parents(scope: ast.AST) -> Dict[ast.AST, ast.AST]:
    result: Dict[ast.AST, ast.AST] = {}
    for parent in ast.walk(scope):
        for child in ast.iter_child_nodes(parent):
            result[child] = parent
    return result


def _is_thread_call(call: ast.Call) -> bool:
    name = _dotted_name(call.func)
    return name in ("threading.Thread", "Thread") or (
        isinstance(call.func, ast.Attribute) and call.func.attr == "Thread"
    )


def _is_executor_call(node: ast.AST) -> bool:
    if not isinstance(node, ast.Call):
        return False
    name = _dotted_name(node.func)
    return name.endswith("ThreadPoolExecutor") or name.endswith("ProcessPoolExecutor")


# Calls that observe tasks/futures passed as arguments, not just via the
# variable itself. Both dotted and bare names are covered (direct imports).
_OBSERVER_CALLS = {
    "asyncio.gather", "asyncio.wait", "asyncio.wait_for", "asyncio.as_completed",
    "gather", "wait", "wait_for", "as_completed",
    "concurrent.futures.wait", "concurrent.futures.as_completed",
    "futures.wait", "futures.as_completed",
    "run_until_complete",
}


def _argument_names(node: ast.AST) -> Iterator[str]:
    """Yield names passed to an observer call, including list/tuple literals."""
    if isinstance(node, ast.Name):
        yield node.id
    elif isinstance(node, ast.Starred):
        yield from _argument_names(node.value)
    elif isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        for element in node.elts:
            yield from _argument_names(element)


class _ScopeChecker:
    def __init__(self, scope: ast.AST, has_background_import: bool) -> None:
        self.scope = scope
        self.has_background_import = has_background_import
        self.parents = _parents(scope)
        self.nodes = list(_walk_no_nested(scope))
        self.awaited: Set[str] = set()
        self.waited: Set[str] = set()
        self.assigned: Set[str] = set()
        self.thread_vars: Set[str] = set()
        self.joined_thread_vars: Set[str] = set()
        self.executor_vars: Set[str] = set()
        self.shutdown_executor_vars: Set[str] = set()
        self._collect_evidence()

    def _collect_evidence(self) -> None:
        for node in self.nodes:
            if isinstance(node, (ast.Assign, ast.AnnAssign)):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                for target in targets:
                    if isinstance(target, ast.Name):
                        self.assigned.add(target.id)
                        if isinstance(node.value, ast.Call):
                            if _is_thread_call(node.value):
                                self.thread_vars.add(target.id)
                            if _is_executor_call(node.value):
                                self.executor_vars.add(target.id)
            if isinstance(node, ast.With):
                for item in node.items:
                    if isinstance(item.optional_vars, ast.Name) and _is_executor_call(
                        item.context_expr
                    ):
                        self.executor_vars.add(item.optional_vars.id)
            if isinstance(node, ast.Await) and isinstance(node.value, ast.Name):
                self.awaited.add(node.value.id)
            if isinstance(node, ast.Call):
                if isinstance(node.func, ast.Attribute):
                    if node.func.attr in ("result", "done", "wait") and isinstance(
                        node.func.value, ast.Name
                    ):
                        self.waited.add(node.func.value.id)
                    if node.func.attr == "join" and isinstance(node.func.value, ast.Name):
                        self.joined_thread_vars.add(node.func.value.id)
                    if node.func.attr == "shutdown" and isinstance(node.func.value, ast.Name):
                        wait_false = any(
                            kw.arg == "wait"
                            and isinstance(kw.value, ast.Constant)
                            and kw.value.value is False
                            for kw in node.keywords
                        )
                        if not wait_false:
                            self.shutdown_executor_vars.add(node.func.value.id)
                if _dotted_name(node.func) in _OBSERVER_CALLS:
                    arguments = list(node.args) + [kw.value for kw in node.keywords]
                    for argument in arguments:
                        for name in _argument_names(argument):
                            self.awaited.add(name)
                            self.waited.add(name)

    def _unobserved(self, call: ast.Call, code: str) -> bool:
        parent = self.parents.get(call)
        if isinstance(parent, ast.Return) or isinstance(parent, (ast.Yield, ast.YieldFrom)):
            return False
        # asyncio.gather(create_task(...)) observes the task inline.
        if isinstance(parent, ast.Call) and _dotted_name(parent.func) in _OBSERVER_CALLS:
            return False
        if isinstance(parent, ast.Expr):
            return True
        if isinstance(parent, ast.Assign):
            names = [target.id for target in parent.targets if isinstance(target, ast.Name)]
            if not names:
                return True
            observed = self.awaited if code == "AW001" else self.waited
            return not any(name in observed for name in names)
        return True

    def _code_for(self, call: ast.Call) -> Optional[str]:
        name = _dotted_name(call.func)
        is_task = name in ("asyncio.create_task", "asyncio.ensure_future") or (
            isinstance(call.func, ast.Attribute)
            and call.func.attr == "create_task"
            and (_dotted_name(call.func.value) == "loop" or name.endswith(".loop.create_task"))
        )
        if is_task and self._unobserved(call, "AW001"):
            return "AW001"

        is_thread_start = False
        if isinstance(call.func, ast.Attribute) and call.func.attr == "start":
            value = call.func.value
            is_thread_start = (isinstance(value, ast.Call) and _is_thread_call(value)) or (
                isinstance(value, ast.Name)
                and value.id in self.thread_vars
                and value.id not in self.joined_thread_vars
            )
        if is_thread_start:
            return "AW002"

        is_background = isinstance(call.func, ast.Attribute) and call.func.attr == "add_task"
        receiver = _dotted_name(call.func.value) if isinstance(call.func, ast.Attribute) else ""
        if is_background and (
            self.has_background_import
            or "background" in receiver.lower()
            or receiver in ("bg", "tasks")
        ):
            return "AW003"

        is_submit = isinstance(call.func, ast.Attribute) and call.func.attr == "submit"
        submit_value = call.func.value if isinstance(call.func, ast.Attribute) else None
        is_submit = is_submit and (
            (
                isinstance(submit_value, ast.Name)
                and submit_value.id in self.executor_vars
                and submit_value.id not in self.shutdown_executor_vars
            )
            or (isinstance(submit_value, ast.Call) and _is_executor_call(submit_value))
            or (
                submit_value is not None
                and "executor" in _dotted_name(submit_value).lower()
                and not (
                    isinstance(submit_value, ast.Name)
                    and submit_value.id in self.shutdown_executor_vars
                )
            )
        )
        if is_submit and self._unobserved(call, "AW004"):
            return "AW004"
        return None

    def findings(self, path: str, lines: Sequence[str]) -> List[Finding]:
        result: List[Finding] = []
        for node in self.nodes:
            if not isinstance(node, ast.Call):
                continue
            code = self._code_for(node)
            if code is None or _suppressed(lines, node.lineno, code):
                continue
            message = MESSAGES[code]
            if code == "AW002" and any(
                keyword.arg == "daemon" for keyword in node.keywords
            ):
                message = message.replace("makes it worse", "is explicitly requested")
            result.append(Finding(code, message, path, node.lineno, node.col_offset))
        return result


def check_source(source: str, path: str, globs: Sequence[str] = ()) -> List[Finding]:
    """Return findings for one source string; non-Lambda modules produce none."""
    tree = ast.parse(source, filename=path)
    if not _is_lambda_module(tree, path, globs):
        return []
    lines = source.splitlines()
    has_background_import = any(
        isinstance(node, ast.ImportFrom)
        and node.module in ("fastapi", "starlette.background")
        and any(alias.name == "BackgroundTasks" for alias in node.names)
        for node in ast.walk(tree)
    )
    scopes: List[ast.AST] = [tree]
    scopes.extend(
        node
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    )
    findings: List[Finding] = []
    for scope in scopes:
        findings.extend(_ScopeChecker(scope, has_background_import).findings(path, lines))
    return sorted(findings, key=lambda finding: (finding.line, finding.col, finding.code))
