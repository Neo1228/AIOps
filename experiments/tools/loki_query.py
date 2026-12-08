"""Loki LogQL query_range 조회.

서비스·trace_id 로그를 CLI에서 조회한다. Loki 기본 URL은 http://127.0.0.1:3100.
"""

from __future__ import annotations

import argparse
import json
import time
import urllib.parse
import urllib.request

DEFAULT_TIMEOUT_SECONDS = 10


def query(
    base_url: str,
    expression: str,
    minutes: int = 60,
    limit: int = 100,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
) -> dict:
    end = time.time_ns()
    start = end - minutes * 60 * 1_000_000_000
    params = {
        "query": expression,
        "start": str(start),
        "end": str(end),
        "limit": str(limit),
        "direction": "backward",
    }
    url = base_url.rstrip("/") + "/loki/api/v1/query_range?" + urllib.parse.urlencode(params)
    request = urllib.request.Request(url, headers={"Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read())


def entries(result: dict) -> list[dict]:
    items = []
    for stream in result.get("data", {}).get("result", []):
        labels = stream.get("stream", {})
        for timestamp, line in stream.get("values", []):
            items.append({"timestamp": timestamp, "labels": labels, "line": line})
    return items


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--loki-url", default="http://127.0.0.1:3100")
    parser.add_argument("--query", required=True, help='LogQL 예: {service="tool-runtime"}')
    parser.add_argument("--minutes", type=int, default=60)
    parser.add_argument("--limit", type=int, default=100)
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT_SECONDS)
    args = parser.parse_args()
    try:
        result = query(args.loki_url, args.query, args.minutes, args.limit, args.timeout)
    except (OSError, ValueError, json.JSONDecodeError) as error:
        print(f"error: Loki 조회 실패 ({error})")
        return 2
    print(json.dumps(entries(result), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
