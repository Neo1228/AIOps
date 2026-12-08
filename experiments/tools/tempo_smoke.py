"""Tempo 수신·조회 스모크.

실행 중인 Tempo(기본 127.0.0.1:3200)와 OTel Collector(기본 127.0.0.1:4318)가 필요하다.
합성 trace 1건을 OTLP HTTP로 보내고 trace_id 조회·span 수를 확인한다. 실행별 파일 회전과 무관.
"""

from __future__ import annotations

import argparse
import json
import time
import urllib.error
import urllib.request
import uuid


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tempo-url", default="http://127.0.0.1:3200")
    parser.add_argument("--collector-url", default="http://127.0.0.1:4318")
    parser.add_argument("--timeout", type=float, default=10)
    args = parser.parse_args()
    trace_id = uuid.uuid4().hex
    span_id = uuid.uuid4().hex[:16]
    now = time.time_ns()
    payload = {
        "resourceSpans": [
            {
                "resource": {
                    "attributes": [{"key": "service.name", "value": {"stringValue": "tempo-smoke"}}]
                },
                "scopeSpans": [
                    {
                        "spans": [
                            {
                                "traceId": trace_id,
                                "spanId": span_id,
                                "name": "tempo-smoke",
                                "kind": 1,
                                "startTimeUnixNano": str(now),
                                "endTimeUnixNano": str(now + 1_000_000),
                                "status": {},
                            }
                        ]
                    }
                ],
            }
        ]
    }
    try:
        _ready(args.tempo_url, args.timeout)
        _post(args.collector_url + "/v1/traces", payload, args.timeout)
        trace = _get_with_retry(
            f"{args.tempo_url}/api/traces/{trace_id}", {"Accept": "application/json"}, args.timeout
        )
    except (OSError, ValueError, json.JSONDecodeError) as error:
        print(json.dumps({"ok": False, "error": str(error)}, ensure_ascii=False))
        return 2
    spans = sum(
        len(scope.get("spans", []))
        for batch in trace.get("batches", [])
        for scope in batch.get("scopeSpans", [])
    )
    print(json.dumps({"ok": spans == 1, "trace_id": trace_id, "spans": spans}, ensure_ascii=False))
    return 0 if spans == 1 else 1


def _ready(base_url: str, timeout: float) -> None:
    with urllib.request.urlopen(base_url.rstrip("/") + "/ready", timeout=timeout) as response:
        if response.status != 200:
            raise ValueError(f"tempo ready {response.status}")


def _post(url: str, payload: dict, timeout: float) -> None:
    request = urllib.request.Request(
        url, data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"}, method="POST"
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        if response.status >= 300:
            raise ValueError(f"collector {response.status}")


def _get_with_retry(url: str, headers: dict, timeout: float) -> dict:
    last_error: Exception | None = None
    for _ in range(10):
        try:
            return _get(url, headers, timeout)
        except urllib.error.HTTPError as error:
            if error.code != 404:
                raise
            last_error = error
            time.sleep(0.5)
    raise ValueError(f"trace not found after retries: {last_error}")


def _get(url: str, headers: dict, timeout: float) -> dict:
    request = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read())


if __name__ == "__main__":
    raise SystemExit(main())
