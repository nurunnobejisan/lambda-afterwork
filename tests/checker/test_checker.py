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

AW001_NEGATIVE = """\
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

AW001_LOOP_TASK = """\
import asyncio

async def work():
    return None

async def lambda_handler(event, context):
    loop = asyncio.get_running_loop()
    task = loop.create_task(work())
    await task
    return {"ok": True}
"""

AW002_NEGATIVE = """\
import threading
from mangum import Mangum

def work():
    return None

def handler(event, context):
    thread = threading.Thread(target=work)
    thread.start()
    thread.join()
    return {"ok": True}
"""

AW003_NEGATIVE = """\
from mangum import Mangum

def work():
    return None

def handler(event, context):
    queue.add_task(work)
    return {"ok": True}
"""

AW004_NEGATIVE = """\
from concurrent.futures import ThreadPoolExecutor
from mangum import Mangum

def work():
    return 1

def handler(event, context):
    executor = ThreadPoolExecutor()
    future = executor.submit(work)
    return future.result()
"""


def _codes(source: str) -> list[str]:
    return [finding.code for finding in check_source(source, "app.py")]


AW001_OBSERVER_SOURCES = {
    "gather": """\
import asyncio
from mangum import Mangum

async def work():
    return None

async def handler(event, context):
    task = asyncio.create_task(work())
    await asyncio.gather(task)
    return {"ok": True}
""",
    "wait_for": """\
import asyncio
from mangum import Mangum

async def work():
    return None

async def handler(event, context):
    task = asyncio.create_task(work())
    await asyncio.wait_for(task, 1)
    return {"ok": True}
""",
    "wait": """\
import asyncio
from mangum import Mangum

async def work():
    return None

async def handler(event, context):
    task = asyncio.create_task(work())
    await asyncio.wait([task])
    return {"ok": True}
""",
    "as_completed": """\
import asyncio
from mangum import Mangum

async def work():
    return None

async def handler(event, context):
    task = asyncio.create_task(work())
    for done in asyncio.as_completed([task]):
        await done
    return {"ok": True}
""",
    "inline": """\
import asyncio
from mangum import Mangum

async def work():
    return None

async def handler(event, context):
    await asyncio.gather(asyncio.create_task(work()))
    return {"ok": True}
""",
}

AW004_OBSERVER_SOURCES = {
    "dotted": """\
import concurrent.futures
from mangum import Mangum

def work():
    return 1

def handler(event, context):
    executor = concurrent.futures.ThreadPoolExecutor()
    future = executor.submit(work)
    concurrent.futures.wait([future])
    return {"ok": True}
""",
    "direct import": """\
from concurrent.futures import ThreadPoolExecutor, wait
from mangum import Mangum

def work():
    return 1

def handler(event, context):
    future = ThreadPoolExecutor().submit(work)
    wait([future])
    return {"ok": True}
""",
}


def test_aw003_message_matches_required_wording() -> None:
    assert MESSAGES["AW003"] == (
        "BackgroundTasks run before the Lambda response is returned; "
        "this adds latency, it does not defer work."
    )


def test_all_four_rules_positive() -> None:
    findings = check_source(SOURCE, "app.py")
    assert {finding.code for finding in findings} == {"AW001", "AW002", "AW003", "AW004"}
    assert MESSAGES["AW003"] in [finding.message for finding in findings]


def test_aw001_negative() -> None:
    assert _codes(AW001_NEGATIVE) == []


def test_aw001_flags_unawaited_loop_task() -> None:
    source = AW001_LOOP_TASK.replace("    await task\n", "")
    assert _codes(source) == ["AW001"]


def test_aw001_accepts_awaited_loop_task() -> None:
    assert _codes(AW001_LOOP_TASK) == []


def test_aw001_observer_calls_are_not_findings() -> None:
    for name, source in AW001_OBSERVER_SOURCES.items():
        assert _codes(source) == [], name


def test_aw001_false_positive_suppressed() -> None:
    source = AW001_NEGATIVE.replace(
        "        task = asyncio.create_task(work())",
        "        task = asyncio.create_task(work())  # afterwork: ignore[AW001]",
    )
    assert _codes(source) == []


def test_aw002_negative() -> None:
    assert _codes(AW002_NEGATIVE) == []


def test_aw002_false_positive_suppressed() -> None:
    source = AW002_NEGATIVE.replace(
        "    thread.start()", "    thread.start()  # afterwork: ignore[AW002]"
    )
    assert _codes(source) == []


def test_aw003_negative() -> None:
    assert _codes(AW003_NEGATIVE) == []


def test_aw003_false_positive_suppressed() -> None:
    source = """\
from fastapi import BackgroundTasks
from mangum import Mangum

def work():
    return None

def handler(event, background_tasks: BackgroundTasks):
    background_tasks.add_task(work)  # afterwork: ignore[AW003]
    return {"ok": True}
"""
    assert _codes(source) == []


def test_aw004_negative() -> None:
    assert _codes(AW004_NEGATIVE) == []


def test_aw004_observer_calls_are_not_findings() -> None:
    for name, source in AW004_OBSERVER_SOURCES.items():
        assert _codes(source) == [], name


def test_aw004_false_positive_suppressed() -> None:
    source = AW004_NEGATIVE.replace(
        "    future = executor.submit(work)",
        "    future = executor.submit(work)  # afterwork: ignore[AW004]",
    )
    assert _codes(source) == []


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
    findings = check_source(source, "src/todos.py", ["src/*.py"])
    assert [finding.code for finding in findings] == ["AW001"]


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
    assert "AW002 " + MESSAGES["AW002"] in messages


def test_flake8_plugin_yields_findings() -> None:
    checker = AWChecker(ast.parse(SOURCE), "app.py", SOURCE.splitlines(keepends=True))
    messages = [message for _, _, message, _ in checker.run()]
    assert "AW003 " + MESSAGES["AW003"] in messages


def test_noqa_suppression_works_in_cli_and_flake8() -> None:
    source = """\
import asyncio
from mangum import Mangum

async def work():
    return None

def handler(event, context):
    asyncio.create_task(work())  # noqa: AW001
    return {"ok": True}
"""
    assert _codes(source) == []
    checker = AWChecker(ast.parse(source), "app.py", source.splitlines(keepends=True))
    assert list(checker.run()) == []


def test_cli_github_annotations_format(tmp_path, capsys) -> None:
    bad = tmp_path / "bad.py"
    bad.write_text(SOURCE, encoding="utf-8")
    assert main(["check", str(bad), "--format", "github"]) == 1
    out = capsys.readouterr().out
    assert "::warning file=" in out
    assert "title=AW001::AW001:" in out


def test_aw004_executor_shutdown_wait_true_is_not_flagged() -> None:
    source = """\
from concurrent.futures import ThreadPoolExecutor
from mangum import Mangum

def work():
    return 1

def handler(event, context):
    executor = ThreadPoolExecutor()
    executor.submit(work)
    executor.shutdown(wait=True)
    return {"ok": True}
"""
    assert _codes(source) == []


def test_flake8_plugin_codes_are_selectable() -> None:
    checker = AWChecker(ast.parse(SOURCE), "app.py", SOURCE.splitlines(keepends=True))
    messages = [message for _, _, message, _ in checker.run()]
    assert {message.split(" ", 1)[0] for message in messages} == {
        "AW001", "AW002", "AW003", "AW004",
    }
