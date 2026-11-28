# Examples

Two generic SAM templates are included for release prep:

- `plain_handler/` — `@after_response` on a plain Python handler.
- `fastapi/` — `Afterwork` dependency plus `wrap(Mangum(app), app)`.

They contain no secrets, account IDs, client names, or employer names. They have **not** been deployed here: no AWS profile was provided and the AWS CLI is unavailable. Do not deploy or publish anything without explicit approval.
