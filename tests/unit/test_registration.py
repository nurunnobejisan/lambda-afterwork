import importlib

import pytest

import lambda_afterwork
from lambda_afterwork import extension as extension_module


def test_registration_failure_at_init_is_loud(monkeypatch) -> None:
    registration_error = RuntimeError("Extensions API refused registration")

    def refuse(self):  # type: ignore[no-untyped-def]
        raise registration_error

    with monkeypatch.context() as patch:
        patch.setenv("AWS_LAMBDA_RUNTIME_API", "127.0.0.1:9")
        patch.setattr(extension_module.Extension, "_register", refuse)
        extension_module._default_extension = None
        with pytest.raises(RuntimeError, match="could not register its internal extension") as err:
            importlib.reload(lambda_afterwork)

    extension_module._default_extension = None
    importlib.reload(lambda_afterwork)
    assert "move the import to the top level of the handler module" in str(err.value)
    assert err.value.__cause__ is registration_error
    assert lambda_afterwork.is_lambda_env() is False
