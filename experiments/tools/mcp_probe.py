#!/usr/bin/env python3
"""MCP Streamable HTTP 스모크 프로브.

도구: tool-runtime `POST /mcp`. initialize → notifications/initialized → tools/list →
tools/call(calculator) 순서로 호출하고 단계별 지연을 기록한다.

    python3 experiments/tools/mcp_probe.py --out experiments/runs/mcp-probe.json
"""

from __future__ import annotations

import argparse
import json
import time
import urllib.request
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

MCP_URL = "http://127.0.0.1:8084/mcp"
PROTOCOL_VERSION = "2026-07-28"


def post(
    payload: dict[str, Any], url: str, timeout: float = 10.0
) -> tuple[int, dict[str, Any] | None, float]:
    body = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    started = time.perf_counter()
    with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 (로컬)
        raw = response.read()
        status = response.status
    elapsed_ms = round((time.perf_counter() - started) * 1000, 2)
    document = json.loads(raw.decode("utf-8")) if raw else None
    return status, document, elapsed_ms


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, help="결과 JSON 저장 경로")
    parser.add_argument("--url", default="http://127.0.0.1:8084/mcp")
    args = parser.parse_args()

    url = args.url

    results: list[dict[str, Any]] = []
    init = post(
        {
            "jsonrpc": "2.0",
            "id": "init",
            "method": "initialize",
            "params": {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": "aiops-mcp-probe", "version": "1.0.0"},
            },
        },
        url,
    )
    results.append({"step": "initialize", "status": init[0], "latency_ms": init[2], "body": init[1]})

    notify = post({"jsonrpc": "2.0", "method": "notifications/initialized"}, url)
    results.append({"step": "initialized", "status": notify[0], "latency_ms": notify[2], "body": notify[1]})

    listed = post({"jsonrpc": "2.0", "id": "list", "method": "tools/list", "params": {}}, url)
    tools = (listed[1] or {}).get("result", {}).get("tools", [])
    results.append(
        {
            "step": "tools/list",
            "status": listed[0],
            "latency_ms": listed[2],
            "tool_count": len(tools),
            "tool_names": [tool.get("name") for tool in tools],
        }
    )

    called = post(
        {
            "jsonrpc": "2.0",
            "id": str(uuid.uuid4()),
            "method": "tools/call",
            "params": {"name": "calculator", "arguments": {"expression": "12*7"}},
        },
        url,
    )
    result = (called[1] or {}).get("result", {})
    results.append(
        {
            "step": "tools/call",
            "status": called[0],
            "latency_ms": called[2],
            "is_error": result.get("isError"),
            "structured_content": result.get("structuredContent"),
        }
    )

    document = {
        "started_at": datetime.now(UTC).isoformat(),
        "endpoint": url,
        "results": results,
    }
    print(json.dumps(results, ensure_ascii=False, indent=2))
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(document, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
