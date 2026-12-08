"""Alloy 로그 수집 스모크.

tool-runtime 실행 로그를 Alloy가 Loki로 전달하는지 확인하고 수집 지연을 잰다.
"""

from __future__ import annotations

import argparse
import json
import time
import urllib.parse
import urllib.request
import uuid

DEFAULT_TIMEOUT_SECONDS = 10
WORKSPACE_ID = "00000000-0000-4000-8000-000000000001"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--alloy-url", default="http://127.0.0.1:12345")
    parser.add_argument("--loki-url", default="http://127.0.0.1:3100")
    parser.add_argument("--tool-runtime-url", default="http://127.0.0.1:8084")
    parser.add_argument("--wait", type=float, default=15.0)
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT_SECONDS)
    args = parser.parse_args()
    run_id = str(uuid.uuid4())
    try:
        ready = _status(args.alloy_url.rstrip("/") + "/-/ready", args.timeout)
        _execute(args.tool_runtime_url, run_id, args.timeout)
        entry, elapsed = _wait_for_log(args.loki_url, run_id, args.wait, args.timeout)
    except (OSError, ValueError, json.JSONDecodeError) as error:
        print(json.dumps({"ok": False, "error": str(error)}, ensure_ascii=False))
        return 2
    print(
        json.dumps(
            {
                "ok": ready == 200 and entry is not None,
                "alloy_ready": ready,
                "run_id": run_id,
                "delivery_seconds": round(elapsed, 3),
                "labels": entry.get("stream") if entry else None,
            },
            ensure_ascii=False,
        )
    )
    return 0 if ready == 200 and entry is not None else 1


def _execute(base_url: str, run_id: str, timeout: float) -> None:
    body = {
        "workspace_id": WORKSPACE_ID,
        "run_id": run_id,
        "tool_call_id": "alloy-smoke",
        "tool_name": "calculator",
        "arguments": {"expression": "6*7"},
    }
    request = urllib.request.Request(
        base_url.rstrip("/") + "/v1/tool-executions",
        data=json.dumps(body).encode(),
        headers={
            "Content-Type": "application/json",
            "Idempotency-Key": "alloy-smoke-" + uuid.uuid4().hex,
        },
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        response.read()


def _wait_for_log(loki_url: str, run_id: str, wait: float, timeout: float) -> tuple[dict | None, float]:
    query = '{job="integrations/docker",service="tool-runtime"} |= "' + run_id + '"'
    deadline = time.monotonic() + wait
    started = time.monotonic()
    while time.monotonic() < deadline:
        result = _query(loki_url, query, timeout)
        streams = result.get("data", {}).get("result", [])
        if streams and streams[0].get("values"):
            return streams[0], time.monotonic() - started
        time.sleep(0.2)
    return None, time.monotonic() - started


def _query(loki_url: str, query: str, timeout: float) -> dict:
    url = (
        loki_url.rstrip("/")
        + "/loki/api/v1/query_range?"
        + "query="
        + urllib.parse.quote(query)
        + "&limit=1&direction=backward"
    )
    with urllib.request.urlopen(url, timeout=timeout) as response:
        return json.loads(response.read())


def _status(url: str, timeout: float) -> int:
    with urllib.request.urlopen(url, timeout=timeout) as response:
        return response.status


if __name__ == "__main__":
    raise SystemExit(main())
