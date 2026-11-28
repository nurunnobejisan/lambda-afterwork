# Checkpoint A — pre-public checklist

- [x] README has the Phase 0 table, exact local versions, and the exact label `local fake (models freeze by design; not evidence of Lambda behaviour)`.
- [x] Every real-Lambda cell says `not measured on AWS`.
- [x] Core, FastAPI/Mangum adapter, and AW001–AW004 checker are implemented and tested.
- [x] Docs site builds with `mkdocs build --strict`.
- [x] Full-history `gitleaks detect --log-opts="--all"` output recorded below.
- [x] Employer/client-name scan recorded below.
- [ ] Wait for the exact chat approval phrase `make it public`. Do not change visibility before it.

gitleaks 8.30.1 output (tracked history):

```text
14 commits scanned.
no leaks found
```

Tracked-file name scan, excluding this checklist so the recorded pattern is not self-matched:

```text
git grep -n -i -E '<name-pattern>' -- . ':(exclude)launch/checkpoint-a.md'

PLAN.md:6:Hard rules: no employer/client code or names; no secrets or AWS account IDs; no visibility change, publish, deploy, or spend without explicit approval. One session only.
README.md:18:The 10-line problem demo (generic todo API, no client/employer data):
examples/README.md:8:They contain no secrets, account IDs, client names, or employer names. They have **not** been deployed here: no AWS profile was provided and the AWS CLI is unavailable. Do not deploy or publish anything without explicit approval.
```

The three matches are policy/statements of absence, not employer or client names. No visibility change, publish, deploy, or spend has occurred.
