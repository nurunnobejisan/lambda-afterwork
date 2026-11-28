# Changelog

## v0.1.0 — ready to tag, not published yet

- Core after-response drain is stdlib-only and keyed to the INVOKE `requestId`; `deadlineMs` is authoritative.
- FastAPI/Mangum support is available through the `fastapi` extra.
- AST-based checker ships a CLI and the flake8 `AW` entry point.
- Local-only Phase 0 reproducer and evidence are included. **AWS benchmark: coming in v0.1.**

Publishing happens only when a `v*` tag is pushed and the PyPI trusted-publishing environment is configured.
