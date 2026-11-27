# Workspace token quota policy

## Quota period

Every workspace has one token quota per billing period. The quota limit counts input tokens plus output tokens of all model calls made by agent runs in the workspace. Usage resets when a new period starts.

## Reservation before model calls

An agent run reserves tokens from the workspace quota before it calls a model. The reservation holds the requested tokens so that concurrent runs in the same workspace cannot spend the same remaining quota twice.

- A reservation starts in status RESERVED.
- A reservation expires five minutes after creation if it is neither captured nor released.
- Expired reservations return their tokens to the remaining quota.

## Capture and release

When a run finishes, the orchestrator captures the reservation with the actual input and output tokens. Actual usage may exceed the reserved amount; the full actual usage is recorded so that consumed tokens are never lost. When a run fails before any model output, the orchestrator releases the reservation and the reserved tokens return to the remaining quota.

## Quota exceeded

A reservation request larger than the remaining quota is rejected with HTTP 429 and error code QUOTA_EXCEEDED. This is a policy rejection, not a system failure. Clients should not retry immediately; the remaining quota only grows when other reservations are released or expire, or when a new period starts.
