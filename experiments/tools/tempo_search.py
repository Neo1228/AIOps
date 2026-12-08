"""Tempo HTTP search API로 trace 목록을 조회한다.

Tempo `GET /api/search`의 TraceQL·태그 기반 검색을 감싼다. Grafana 없이 CLI에서
서비스·기간 조건으로 trace_id를 찾을 때 사용한다.
"""

from __future__ import annotations

import argparse
import json
import urllib.parse
import urllib.request

DEFAULT_TIMEOUT_SECONDS = 10


def search(
    base_url: str,
    service: str | None,
    start: int | None,
    end: int | None,
    limit: int,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
) -> dict:
    params: dict[str, str] = {"limit": str(limit)}
    if service:
        params["tags"] = f"service.name={service}"
    if start is not None:
        params["start"] = str(start)
    if end is not None:
        params["end"] = str(end)
    url = base_url.rstrip("/") + "/api/search?" + urllib.parse.urlencode(params)
    request = urllib.request.Request(url, headers={"Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read())


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tempo-url", default="http://127.0.0.1:3200")
    parser.add_argument("--service")
    parser.add_argument("--start", type=int, help="Unix seconds")
    parser.add_argument("--end", type=int, help="Unix seconds")
    parser.add_argument("--limit", type=int, default=20)
    args = parser.parse_args()
    try:
        result = search(args.tempo_url, args.service, args.start, args.end, args.limit)
    except (OSError, ValueError, json.JSONDecodeError) as error:
        print(f"error: Tempo 검색 실패 ({error})")
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
