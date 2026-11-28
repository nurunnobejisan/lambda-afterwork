import ast
import json

from lambda_afterwork.checker.cli import main
from lambda_afterwork.checker.flake8_plugin import AWChecker
from lambda_afterwork.checker.rules import MESSAGES, check_source

SOURCE = """\
import asyncio
import threading
from concurrent.futures import ThreadPoolExecutor
from fastapi import BackgroundTasks
from mangum import Mangum

def work():
    return None

async def async_work():
    return None

def handler(event, context):
    asyncio.create_task(async_work())
    threading.Thread(target=work, daemon=True).start()
    ThreadPoolExecutor().submit(work)
    return {"ok": True}

async def route(bg: BackgroundTasks):
    bg.add_task(work)
    return {"ok": True}
"""


def test_all_four_rules_are_detected() -> None:
    findings = check_source(SOURCE, "app.py")
    assert {finding.code for finding in findings} == {"AW001", "AW002", "AW003", "AW004"}
    assert MESSAGES["AW003"] in [finding.message for finding in findings][0:4] or any(
        "added latency" in finding.message for finding in findings
    )


def test_awaited_task_is_not_flagged() -> None:
    source = """\
import asyncio
from mangum import Mangum

async def work():
    return None

def lambda_handler(event, context):
    async def run():
        task = asyncio.create_task(work())
        await task
    return asyncio.run(run())
"""
    assert [finding.code for finding in check_source(source, "app.py")] == []


def test_waited_executor_result_is_not_flagged() -> None:
    source = """\
from concurrent.futures import ThreadPoolExecutor
from mangum import Mangum

def work():
    return 1

def handler(event, context):
    executor = ThreadPoolExecutor()
    future = executor.submit(work)
    return future.result()
"""
    assert [finding.code for finding in check_source(source, "app.py")] == []


def test_inline_and_previous_line_suppressions() -> None:
    source = """\
import asyncio
from mangum import Mangum

async def work():
    return None

def handler(event, context):
    asyncio.create_task(work())  # afterwork: ignore[AW001]
    # afterwork: ignore[AW002]
    threading.Thread(target=work).start()
    return {"ok": True}
"""  # noqa: F821
    assert [finding.code for finding in check_source(source, "app.py")] == []


def test_non_lambda_module_is_skipped() -> None:
    source = """\
import asyncio

async def work():
    return None

def ordinary_function():
    asyncio.create_task(work())
"""
    assert check_source(source, "not_lambda.py") == []


def test_glob_can_force_lambda_detection() -> None:
    source = """\
import asyncio

async def work():
    return None

def ordinary_function():
    asyncio.create_task(work())
"""
    assert [finding.code for finding in check_source(source, "src/todos.py", ["src/*.py"])] == [
        "AW001"
    ]


def test_cli_json_and_exit_codes(tmp_path, capsys) -> None:
    bad = tmp_path / "bad.py"
    bad.write_text(SOURCE, encoding="utf-8")
    assert main(["check", str(bad), "--json"]) == 1
    payload = json.loads(capsys.readouterr().out)
    assert "AW001" in {row["code"] for row in payload}

    good = tmp_path / "good.py"
    good.write_text("value = 1\n", encoding="utf-8")
    assert main(["check", str(good)]) == 0
    assert "no afterwork findings" in capsys.readouterr().out


def test_cli_scans_directories_and_ignores_virtualenvs(tmp_path, capsys) -> None:
    (tmp_path / "app.py").write_text(SOURCE, encoding="utf-8")
    venv = tmp_path / ".venv"
    venv.mkdir()
    (venv / "ignored.py").write_text(SOURCE, encoding="utf-8")

    assert main(["check", str(tmp_path), "--quiet"]) == 1
    output = capsys.readouterr().out
    assert "app.py" in output
    assert ".venv" not in output


def test_flake8_plugin_reads_file_when_lines_are_missing(tmp_path) -> None:
    path = tmp_path / "plugin_source.py"
    path.write_text(SOURCE, encoding="utf-8")
    checker = AWChecker(ast.parse(SOURCE), str(path), None)
    messages = [message for _, _, message, _ in checker.run()]
    assert any("thread froze until the next invocation" in message for message in messages)


def test_flake8_plugin_yields_findings() -> None:
    checker = AWChecker(ast.parse(SOURCE), "app.py", SOURCE.splitlines(keepends=True))
    messages = [message for _, _, message, _ in checker.run()]
    assert any("thread froze until the next invocation" in message for message in messages)
    assert any("added latency" in message for message in messages)
