# Error responses

## Problem details format

All services return errors as RFC 9457 problem details with media type application/problem+json. Besides type, title, status, detail and instance, every error carries code, category and request_id. The X-Request-Id response header has the same value as request_id; include it when reporting an issue.

## Policy rejection and system failure

The category field separates expected rejections from failures.

- POLICY_REJECTION: the request was refused by a rule, for example invalid input, unknown resource or exceeded quota. Status codes 400, 404, 409, 422 and 429.
- SYSTEM_FAILURE: the platform could not complete a valid request. Status codes 500, 502, 503 and 504.

Alerting and error budgets count only SYSTEM_FAILURE responses.

## Idempotent requests

Create requests carry an Idempotency-Key header. Repeating a request with the same key and the same body returns the original result. The same key with a different body is rejected with 422 IDEMPOTENCY_KEY_REUSED, and a repeat that arrives while the first request is still running gets 409 IDEMPOTENCY_REQUEST_IN_PROGRESS.
