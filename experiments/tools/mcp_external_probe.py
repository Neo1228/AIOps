#!/usr/bin/env python3
"""외부 MCP 툴 실행·동시성 프로브.

tool-runtime이 외부 MCP 서버의 툴을 레지스트리에 가져왔는지 확인하고, 동시 호출 지연·오류를 집계한다.

    python3 experiments/tools/mcp_external_probe.py \
      --tool mcp_sdk_sum_numbers --out experiments/runs/mcp-external-concurrency.json
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import statistics
import time
import urllib.request
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

TOOL_RUNTIME = "http://127.0.0.1:8084"


def get_tools(base: str) -> list[str]:
    with urllib.request.urlopen(f"{base}/v1/tools", timeout=10) as response:  # noqa: S310 (로컬)
        document = json.load(response)
    return [item["tool_name"] for item in document["items"]]


def execute(base: str, tool: str, index: int) -> tuple[float, bool, str | None]:
    body = {
        "workspace_id": str(uuid.uuid4()),
        "run_id": str(uuid.uuid4()),
        "tool_call_id": f"mcp-external-{index}",
        "tool_name": tool,
        "arguments": {"values": [1, 2.5, 3]},
    }
    request = urllib.request.Request(
        f"{base}/v1/tool-executions",
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json", "Idempotency-Key": str(uuid.uuid4())},
    )
    started = time.perf_counter()
    try:
        with urllib.request.urlopen(request, timeout=20) as response:  # noqa: S310 (로컬)
            document = json.load(response)
        ok = document.get("status") == "COMPLETED" and document.get("output", {}).get("sum") == 6.5
        return round((time.perf_counter() - started) * 1000, 2), ok, None
    except Exception as error:  # noqa: BLE001 - 프로브는 오류를 결과로 기록
        return round((time.perf_counter() - started) * 1000, 2), False, str(error)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", default=TOOL_RUNTIME)
    parser.add_argument("--tool", default="mcp_sdk_sum_numbers")
    parser.add_argument("--requests", type=int, default=50)
    parser.add_argument("--workers", type=int, default=10)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()

    tools = get_tools(args.base)
    if args.tool not in tools:
        print(f"remote tool not registered: {args.tool}; tools={tools}")
        return 2
    for index in range(3):
        execute(args.base, args.tool, -index)
    started_at = datetime.now(UTC).isoformat()
    started = time.perf_counter()
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
        results = list(pool.map(lambda index: execute(args.base, args.tool, index), range(args.requests)))
    elapsed = time.perf_counter() - started
    latencies = sorted(result[0] for result in results)
    document: dict[str, Any] = {
        "started_at": started_at,
        "tool": args.tool,
        "requests": len(results),
        "workers": args.workers,
        "elapsed_s": round(elapsed, 2),
        "throughput_rps": round(len(results) / elapsed, 2),
        "p50_ms": round(statistics.median(latencies), 2),
        "p95_ms": latencies[max(0, int(0.95 * len(latencies)) - 1)],
        "errors": sum(1 for result in results if not result[1]),
        "sample_errors": [result[2] for result in results if result[2]][:3],
    }
    print(json.dumps(document, ensure_ascii=False, indent=2))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(document, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
