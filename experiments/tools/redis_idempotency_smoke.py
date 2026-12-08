"""Redis 공유 멱등 기록 스모크.

실행 중인 tool-runtime과 Redis가 필요하다. 같은 Idempotency-Key로 calculator 실행을
두 번 보내 invocation_id가 같은지 확인한다. Redis 키는 `redis-cli`로 별도 확인한다.
"""

from __future__ import annotations

import argparse
import json
import urllib.request
import uuid

WORKSPACE_ID = "00000000-0000-4000-8000-000000000001"
RUN_ID = "00000000-0000-4000-8000-000000000902"


def execute(base_url: str, key: str, timeout: float) -> dict:
    body = {
        "workspace_id": WORKSPACE_ID,
        "run_id": RUN_ID,
        "tool_call_id": "redis-smoke",
        "tool_name": "calculator",
        "arguments": {"expression": "6*7"},
    }
    request = urllib.request.Request(
        base_url.rstrip("/") + "/v1/tool-executions",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json", "Idempotency-Key": key},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read())


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tool-runtime-url", default="http://127.0.0.1:8084")
    parser.add_argument("--timeout", type=float, default=10)
    args = parser.parse_args()
    key = "redis-smoke-" + uuid.uuid4().hex
    try:
        first = execute(args.tool_runtime_url, key, args.timeout)
        second = execute(args.tool_runtime_url, key, args.timeout)
    except (OSError, ValueError, json.JSONDecodeError) as error:
        print(json.dumps({"ok": False, "error": str(error)}, ensure_ascii=False))
        return 2
    ok = first.get("invocation_id") == second.get("invocation_id")
    print(
        json.dumps(
            {
                "ok": ok,
                "key": key,
                "invocation_id": first.get("invocation_id"),
                "output": first.get("output"),
                "reused": second.get("invocation_id") == first.get("invocation_id"),
            },
            ensure_ascii=False,
        )
    )
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
