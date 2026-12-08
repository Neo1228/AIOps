"""외부 MCP 카탈로그 툴 발견·호출 스모크.

실행 중인 tool-runtime과 mcp-catalog가 필요하다. Docker Compose `make up` 후 사용.
"""

from __future__ import annotations

import json
import os
import sys
import urllib.request
import uuid

TOOL_RUNTIME = os.getenv("TOOL_RUNTIME_URL", "http://127.0.0.1:8084")
TOOL_NAME = os.getenv("MCP_TOOL_NAME", "mcp_catalog_service_list")
WORKSPACE_ID = "00000000-0000-4000-8000-000000000001"
RUN_ID = "00000000-0000-4000-8000-000000000901"


def request(method: str, path: str, body: dict | None = None, headers: dict | None = None) -> dict:
    data = None if body is None else json.dumps(body).encode()
    request_headers = {"Content-Type": "application/json"}
    request_headers.update(headers or {})
    http_request = urllib.request.Request(
        TOOL_RUNTIME + path,
        data=data,
        headers=request_headers,
        method=method,
    )
    with urllib.request.urlopen(http_request, timeout=10) as response:
        return json.loads(response.read())


def main() -> int:
    tools = request("GET", "/v1/tools")
    names = [item["tool_name"] for item in tools.get("items", [])]
    catalog_tools = sorted(name for name in names if name.startswith("mcp_catalog_"))
    if TOOL_NAME not in catalog_tools:
        print(json.dumps({"tools": names, "error": f"{TOOL_NAME} not discovered"}), file=sys.stderr)
        return 1

    execution = request(
        "POST",
        "/v1/tool-executions",
        {
            "workspace_id": WORKSPACE_ID,
            "run_id": RUN_ID,
            "tool_call_id": "smoke-" + uuid.uuid4().hex[:8],
            "tool_name": TOOL_NAME,
            "arguments": {},
        },
        {"Idempotency-Key": "mcp-smoke-" + uuid.uuid4().hex},
    )
    print(
        json.dumps(
            {
                "discovered": catalog_tools,
                "tool": TOOL_NAME,
                "status": execution.get("status"),
                "output": execution.get("output"),
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
