from bench.phase0_repro import run_all


def test_phase0_measured_outcomes() -> None:
    payload = run_all()
    assert payload["aws_measured"] is False

    results = payload["results"]
    assert results["plain_thread"]["done_before_return"] is False
    assert results["plain_thread"]["done_after_thaw"] is True

    assert results["create_task"]["done_before_return"] is False
    assert results["create_task"]["done_after_wait"] is False

    assert results["background_tasks"]["done_before_return"] is True
    assert results["background_tasks"]["elapsed_ms"] >= 20

    assert results["daemon_thread"]["done_before_return"] is False
    assert results["daemon_thread"]["done_after_thaw"] is True

    assert all(row["real_lambda"] == "AWS benchmark: coming in v0.1" for row in payload["rows"])
