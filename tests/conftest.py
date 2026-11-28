import pytest

from lambda_afterwork import registry


@pytest.fixture(autouse=True)
def _reset_registry_wrapped_flag() -> None:
    yield
    with registry._lock:
        registry._wrapped = False
        registry._released.clear()
        registry._states.clear()
