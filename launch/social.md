# Social drafts — not posted

1. `lambda-afterwork` now has a stdlib-only core, a FastAPI/Mangum adapter, and an AST checker for AW001–AW004. Local evidence only; no AWS measurement claimed. https://github.com/nurunnobejisan/lambda-afterwork

2. Phase 0 local fake: `BackgroundTasks.add_task()` added latency before the response; `asyncio.create_task()` never completed. See the raw evidence and rule docs in the repo. No real-Lambda numbers are claimed.

3. Internal Lambda extensions can drain queued work before `/event/next`. Our implementation is `INVOKE`-only, Init-registered, and covered by fake Lambda timing and isolation tests. Docs and examples are draft-only until approval.
