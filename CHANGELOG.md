# Changelog

## Unreleased

### Phase 0

- Added local-only Phase 0 reproducer and measured table for thread, `create_task`, `BackgroundTasks`, and daemon-thread patterns.
- Re-checked PyPI/GitHub names and Powertools docs; no blocking existing package found.
- No AWS calls, no publishing, no secrets.

### Phase 1

- Added core package: internal extension thread, per-request queue, `defer()`, `@after_response`, contextvars capture, deadline margin, drop/error hooks.
- Added fake Lambda Runtime + Extensions API server and tests; 91% coverage, ruff and mypy strict clean.
