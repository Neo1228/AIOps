"""Tempo HTTP API에서 trace 1건을 조회해 span 요약을 출력한다.

실행 중인 Grafana Tempo(기본 http://127.0.0.1:3200)가 필요하다. 파일 exporter와 달리
trace_id로 직접 조회하며, 결과는 Tempo JSON 응답을 그대로 또는 요약으로 출력한다.
"""

from __future__ import annotations

import argparse
import json
import urllib.error
import urllib.parse
import urllib.request

DEFAULT_TIMEOUT_SECONDS = 10


def fetch_trace(trace_id: str, base_url: str, timeout: float = DEFAULT_TIMEOUT_SECONDS) -> dict:
    if not trace_id.strip():
        raise ValueError("trace_id must not be empty")
    url = base_url.rstrip("/") + "/api/traces/" + urllib.parse.quote(trace_id.strip(), safe="")
    request = urllib.request.Request(url, headers={"Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read())


def summarize(trace: dict, trace_id: str | None = None) -> dict:
    """Tempo JSON의 batches/resourceSpans 구조에서 span 수·서비스·지연을 요약."""
    spans = 0
    services: set[str] = set()
    for batch in trace.get("batches", []) or trace.get("resourceSpans", []):
        resource = batch.get("resource", {})
        for attribute in resource.get("attributes", []):
            if attribute.get("key") == "service.name":
                value = attribute.get("value", {})
                service = value.get("stringValue") or value.get("string_value")
                if service:
                    services.add(service)
        for scope in batch.get("scopeSpans", batch.get("instrumentationLibrarySpans", [])):
            spans += len(scope.get("spans", []))
    return {
        "trace_id": trace.get("traceID") or trace.get("traceId") or trace_id,
        "spans": spans,
        "services": sorted(services),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trace_id")
    parser.add_argument("--tempo-url", default="http://127.0.0.1:3200")
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT_SECONDS)
    parser.add_argument("--raw", action="store_true", help="Tempo 원본 JSON 출력")
    args = parser.parse_args()
    try:
        trace = fetch_trace(args.trace_id, args.tempo_url, args.timeout)
    except (urllib.error.URLError, TimeoutError, ValueError, json.JSONDecodeError) as error:
        print(f"error: Tempo trace 조회 실패 ({error})")
        return 2
    print(json.dumps(trace if args.raw else summarize(trace, args.trace_id), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
