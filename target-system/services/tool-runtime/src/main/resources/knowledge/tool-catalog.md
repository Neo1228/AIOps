# Tool catalog

## Available tools

The tool-runtime service executes only registered tools. Agents see the catalog through GET /v1/tools, which lists each tool name, its JSON Schema input and its execution timeout.

| Tool | Purpose |
| --- | --- |
| calculator | exact decimal arithmetic with + - * / %, parentheses and unary minus |
| knowledge_search | keyword search over the bundled platform operations documents |
| current_time | current date and time in a given IANA time zone |

## Tool errors

- A tool name outside the catalog is rejected with 404 TOOL_NOT_FOUND.
- Arguments that do not match the input schema, an unknown time zone, or a division by zero are rejected with 422 INVALID_TOOL_INPUT.
- A tool that runs longer than its timeout is stopped and the call fails with 504 TOOL_EXECUTION_TIMEOUT.
- An unexpected error inside a tool returns 502 TOOL_EXECUTION_FAILED.

## Execution timeouts

Each tool has its own execution timeout, one second by default and two seconds for knowledge_search. Tool timeouts stay below the five second timeout that the orchestrator applies to tool-runtime calls.
