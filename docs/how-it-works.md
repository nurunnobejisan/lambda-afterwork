# How it works

An internal extension starts during Lambda Init, registers for `INVOKE` events only, and shares the runtime process with the handler. The runtime does not freeze the execution environment until the runtime **and** every extension call `/event/next`; this library drains invocation N's queue before its own next call.

```mermaid
sequenceDiagram
    participant L as Lambda
    participant E as afterwork extension thread
    participant R as Runtime / handler
    participant Q as Per-request queue

    L->>E: Init: register INVOKE only
    L->>R: INVOKE N (requestId, deadlineMs)
    L->>E: INVOKE N (requestId, deadlineMs)
    R->>Q: defer() copies contextvars
    R-->>L: response N
    R->>Q: seal N
    E->>Q: drain N FIFO
    Q-->>E: jobs ran / dropped / errored
    E->>L: /event/next
    L->>R: INVOKE N+1
```

Two maintainer-sized notes:

- An internal extension thread is used instead of a custom runtime because the AWS blog's own pattern keeps one deployment artifact; the tradeoff is careful Init ordering.
- `INVOKE` only is required because the Extensions API forbids internal extensions from registering for `SHUTDOWN`.
- `deadlineMs` from the INVOKE event, not the handler context object, is authoritative for dropping jobs.
