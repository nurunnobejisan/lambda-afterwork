# Contributing to lambda-afterwork

Thanks for helping. This project is small; keep changes focused.

## Before you start

- Open an issue first for anything larger than a typo. Issues in Bangla are welcome.
- The core package uses the Python standard library only. Do not add a FastAPI or Mangum import to the core.
- No employer, client or real customer data in issues, tests or examples. Use generic todo APIs and fake request IDs.

## Local setup

```bash
uv venv --python 3.12 .venv
uv pip install -e ".[dev]"
uv run pytest -q
uv run ruff check src tests
uv run mypy --strict src/lambda_afterwork
```

Python 3.10–3.13 are supported. Tests must pass on all four versions in CI.

## Pull requests

- One change per PR. Add a test for each behaviour change.
- Do not claim AWS measurements. The local fake models a freeze with an event gate; it is not evidence of Lambda behaviour. Mark unmeasured cells as `not measured on AWS`.
- Do not change repository visibility, publish a release, deploy to AWS, or add cloud spend without the maintainer's explicit approval.

## Reporting a bug

Include the Python version, the exact command, the observed output and the expected output.

## Good first issues

Check our [open `good first issue` list](https://github.com/nurunnobejisan/lambda-afterwork/labels/good%20first%20issue) for starter tasks (late-registration error messages, plain handler SAM template example, AW002 false-positive docs, and `loop.create_task` checker tests).
