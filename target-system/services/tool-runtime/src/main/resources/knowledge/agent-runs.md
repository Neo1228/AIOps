# Agent runs

## Run lifecycle

An agent run answers one user message. The orchestrator reserves quota, calls the model, executes requested tools, calls the model again with the tool results, and repeats until the model returns a final answer.

| Status | Meaning |
| --- | --- |
| QUEUED | accepted, not started |
| QUOTA_RESERVED | tokens reserved for the run |
| IN_PROGRESS | model or tool steps running |
| COMPLETED | final answer stored |
| FAILED | stopped by an error |
| INCOMPLETE | stopped by a limit such as max_steps |
| REJECTED | refused by policy, for example quota exceeded |
| CANCELLED | cancelled by the user |

## Step limit

Every agent definition has max_steps. A run that reaches the limit without a final answer ends as INCOMPLETE with reason MAX_STEPS_EXCEEDED. The tokens already used are still captured.

## Steps and retries

Each model call and each tool call is a separate step. A retried call creates a new step; earlier steps keep their final status.
