# Request timeouts and retries

## Timeout budget

Each downstream timeout is shorter than the timeout of its caller, so the caller still has time to report a clear error. The initial values below are assumptions and can be changed through parameters under `/aiops/target/{service}/`.

| Call | Read timeout |
| --- | --- |
| chat-api to agent-orchestrator | 25s |
| whole agent run | 20s |
| agent-orchestrator to llm-gateway | 12s |
| llm-gateway to model provider | 10s |
| agent-orchestrator to tool-runtime | 5s |
| agent-orchestrator to usage-service | 2s |

## Timeout errors

When a downstream call times out, the caller answers HTTP 504 with error code UPSTREAM_TIMEOUT. The response does not say which downstream service was slow; operators find it in traces and logs through the server.service.name attribute.

## Retries

Only idempotent calls are retried, at most two times with exponential backoff and jitter. Model calls are never retried automatically, because a repeated model call is billed again.
