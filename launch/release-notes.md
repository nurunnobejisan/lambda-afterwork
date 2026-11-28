# v0.1.0 release notes (draft — not published)

- Stdlib-only core: `@after_response`, `defer()`, per-request queues, `contextvars.copy_context()`, deadline margin, and `on_dropped`/`on_error` hooks ([design](../PLAN.md#design-implemented-in-phase-1), [core tests](../tests/unit/test_core.py)).
- Internal `INVOKE`-only extension registered during Init; late registration fails loudly ([extension](../src/lambda_afterwork/extension.py), [registration test](../tests/unit/test_registration.py)).
- FastAPI/Mangum adapter: `Afterwork` dependency and `wrap(Mangum(app), app)` ([adapter](../src/lambda_afterwork/adapters/fastapi.py), [end-to-end test](../tests/integration/test_fastapi_adapter.py)).
- Checker CLI with AW001–AW004, JSON output, exit codes, suppressions, flake8 entry point `AW`, and pre-commit hook ([rules](../src/lambda_afterwork/checker/rules.py), [checker tests](../tests/checker/test_checker.py)).
- Docs site, generic SAM examples, and local-only Phase 0 evidence ([docs](../mkdocs.yml), [examples](../examples/README.md), [evidence](../docs/evidence/phase0-local.json)).
- Verification on Python 3.12.16: 38 tests passed, 93% coverage, ruff and mypy strict clean ([plan](../PLAN.md#verification-totals)).

Not included: real-AWS p50/p95 latency, `PostRuntimeExtensionsDuration`, any deploy output, or any published artifact ([bench README](../bench/README.md)).
