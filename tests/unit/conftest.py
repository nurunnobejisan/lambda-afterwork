import pytest


@pytest.fixture(autouse=True)
def _no_lambda_env(monkeypatch):
    monkeypatch.delenv("AWS_LAMBDA_RUNTIME_API", raising=False)
