#!/usr/bin/env python3
"""공식 MCP Python SDK 호환성 프로브.

    uv run --project experiments --with 'mcp>=2.3' \
      python experiments/tools/mcp_sdk_probe.py --out experiments/runs/mcp-sdk-probe.json

tool-runtime `POST /mcp`에 Streamable HTTP로 접속해 initialize, tools/list,
tools/call(calculator)을 호출하고 단계별 지연을 기록한다.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client


async def run(url: str) -> dict[str, Any]:
    steps: list[dict[str, Any]] = []
    async with streamable_http_client(url) as streams:
        read, write = streams[0], streams[1]
        async with ClientSession(read, write) as session:
            started = time.perf_counter()
            init = await session.initialize()
            steps.append(
                {
                    "step": "initialize",
                    "latency_ms": round((time.perf_counter() - started) * 1000, 2),
                    "server": init.server_info.name,
                    "protocol_version": init.protocol_version,
                }
            )

            started = time.perf_counter()
            tools = await session.list_tools()
            steps.append(
                {
                    "step": "tools/list",
                    "latency_ms": round((time.perf_counter() - started) * 1000, 2),
                    "tool_count": len(tools.tools),
                    "tool_names": [tool.name for tool in tools.tools],
                }
            )

            started = time.perf_counter()
            result = await session.call_tool("calculator", {"expression": "12*7"})
            steps.append(
                {
                    "step": "tools/call",
                    "latency_ms": round((time.perf_counter() - started) * 1000, 2),
                    "is_error": result.is_error,
                    "structured_content": result.structured_content,
                }
            )

            started = time.perf_counter()
            prompts = await session.list_prompts()
            steps.append(
                {
                    "step": "prompts/list",
                    "latency_ms": round((time.perf_counter() - started) * 1000, 2),
                    "count": len(prompts.prompts),
                }
            )

            started = time.perf_counter()
            prompt = await session.get_prompt("analyze-incident", {"incident_id": "INC-1"})
            steps.append(
                {
                    "step": "prompts/get",
                    "latency_ms": round((time.perf_counter() - started) * 1000, 2),
                    "messages": len(prompt.messages),
                }
            )

            started = time.perf_counter()
            resources = await session.list_resources()
            steps.append(
                {
                    "step": "resources/list",
                    "latency_ms": round((time.perf_counter() - started) * 1000, 2),
                    "count": len(resources.resources),
                }
            )

            started = time.perf_counter()
            read = await session.read_resource("aiops://knowledge/tool-catalog")
            steps.append(
                {
                    "step": "resources/read",
                    "latency_ms": round((time.perf_counter() - started) * 1000, 2),
                    "contents": len(read.contents),
                }
            )
    return {"started_at": datetime.now(UTC).isoformat(), "endpoint": url, "results": steps}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8084/mcp")
    parser.add_argument("--out", type=Path, help="결과 JSON 저장 경로")
    args = parser.parse_args()

    document = asyncio.run(run(args.url))
    print(json.dumps(document, ensure_ascii=False, indent=2))
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(document, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
