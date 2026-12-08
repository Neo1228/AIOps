"""Loki 수집·조회 스모크.

실행 중인 Loki가 필요하다. `/ready`와 라벨 목록, 기본 LogQL 1건을 확인한다.
"""

from __future__ import annotations

import argparse
import json
import urllib.request

DEFAULT_TIMEOUT_SECONDS = 10


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--loki-url", default="http://127.0.0.1:3100")
    parser.add_argument("--query", default='{service="tool-runtime"}')
    parser.add_argument("--minutes", type=int, default=60)
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT_SECONDS)
    args = parser.parse_args()
    try:
        ready = _status(args.loki_url.rstrip("/") + "/ready", args.timeout)
        labels = _json(args.loki_url.rstrip("/") + "/loki/api/v1/labels", args.timeout)
        result = _json(
            args.loki_url.rstrip("/")
            + "/loki/api/v1/query_range?"
            + "query="
            + urllib.parse.quote(args.query)
            + "&limit=1&direction=backward",
            args.timeout,
        )
    except (OSError, ValueError, json.JSONDecodeError) as error:
        print(json.dumps({"ok": False, "error": str(error)}, ensure_ascii=False))
        return 2
    streams = result.get("data", {}).get("result", [])
    print(
        json.dumps(
            {
                "ok": ready == 200 and bool(labels.get("data")),
                "ready": ready,
                "labels": labels.get("data", []),
                "streams": len(streams),
            },
            ensure_ascii=False,
        )
    )
    return 0 if ready == 200 and labels.get("data") else 1


def _status(url: str, timeout: float) -> int:
    with urllib.request.urlopen(url, timeout=timeout) as response:
        return response.status


def _json(url: str, timeout: float) -> dict:
    with urllib.request.urlopen(url, timeout=timeout) as response:
        return json.loads(response.read())


if __name__ == "__main__":
    raise SystemExit(main())
