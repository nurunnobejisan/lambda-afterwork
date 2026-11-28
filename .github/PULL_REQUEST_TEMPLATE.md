## Summary

<!-- 2-3 sentences: what changed and why. Link the issue if there is one. -->

## Type of change

- [ ] `feat` — new API, checker rule or CLI option
- [ ] `fix` — bug fix
- [ ] `docs` — documentation only
- [ ] `test` — tests only
- [ ] `ci` / `build` — automation and tooling
- [ ] `refactor` — no behaviour change

## Checklist

- [ ] `pytest -q` passes (including the FastAPI extra)
- [ ] `ruff check src tests` passes
- [ ] `mypy --strict src/lambda_afterwork` passes
- [ ] Core package still imports with the standard library only
- [ ] No AWS measurements claimed; unmeasured cells stay `not measured on AWS`
- [ ] Tests use generic todo APIs and fake IDs, never client data

## Behaviour / compatibility notes

<!-- Any change to exit codes, hook semantics or local_mode behaviour. -->
