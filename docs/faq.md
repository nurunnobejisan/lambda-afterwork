# FAQ

## Why not just use BackgroundTasks?

Phase 0 measured it adding latency before the response in the local fake, not being dropped. It is useful when latency is acceptable; it is not an after-response mechanism.

## Why an internal extension instead of a custom runtime?

The opened AWS blog documents this pattern, and it keeps one deployment artifact. The cost is a thread plus strict Init-time registration.

## Can work from invocation N run during N+1?

No by design: queues are keyed by request ID, sealed at response time, drained before the extension's `/event/next`, and popped afterwards. The fake Lambda suite includes 1,000 sequential tenant-isolation invocations and back-to-back release tests.

## What if the handler raises?

It still seals the queue, drains it locally or via the extension, then re-raises. A failed handler must not strand a queue or block the environment.

## Is this durable?

No. Use SQS, EventBridge, or Step Functions for work that must survive retries or environment loss.
