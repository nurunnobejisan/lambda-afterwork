# Checkpoint B — TestPyPI, then PyPI

Nothing here has been run.

1. Wait for explicit chat approval to publish to TestPyPI.
2. Build `python -m build` and upload through Trusted Publishing; no long-lived API token.
3. In a **clean** virtualenv, run `python -m venv /tmp/afterwork-test` and install from TestPyPI with an explicit index URL.
4. Verify `lambda-afterwork check --help`, `from lambda_afterwork import defer, after_response`, and `from lambda_afterwork.adapters.fastapi import Afterwork, wrap` (with the `[fastapi]` extra).
5. Show the clean-venv output here.
6. Wait for a separate explicit chat approval phrase `publish` before PyPI v0.1.0 via Trusted Publishing.
7. Only then tag `v0.1.0`. There is no tag yet.
