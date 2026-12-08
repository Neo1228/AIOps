"""PostgreSQL exporter 스모크.

exporter `/metrics`의 `pg_up`과 지표 수, Prometheus `up{job="postgres"}`를 확인한다.
"""

from __future__ import annotations

import argparse
import json
import urllib.parse
import urllib.request

DEFAULT_TIMEOUT_SECONDS = 10


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exporter-url", default="http://127.0.0.1:19187")
    parser.add_argument("--prometheus-url", default="http://127.0.0.1:19090")
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT_SECONDS)
    args = parser.parse_args()
    try:
        metrics = _text(args.exporter_url.rstrip("/") + "/metrics", args.timeout)
        prometheus = _prometheus_up(args.prometheus_url, args.timeout)
    except (OSError, ValueError, json.JSONDecodeError) as error:
        print(json.dumps({"ok": False, "error": str(error)}, ensure_ascii=False))
        return 2
    pg_up = _value(metrics, "pg_up")
    pg_metrics = sum(1 for line in metrics.splitlines() if line.startswith("pg_"))
    ok = pg_up == 1 and prometheus == 1
    print(
        json.dumps(
            {
                "ok": ok,
                "pg_up": pg_up,
                "pg_metrics": pg_metrics,
                "prometheus_up": prometheus,
            },
            ensure_ascii=False,
        )
    )
    return 0 if ok else 1


def _text(url: str, timeout: float) -> str:
    with urllib.request.urlopen(url, timeout=timeout) as response:
        return response.read().decode()


def _value(metrics: str, name: str) -> float | None:
    for line in metrics.splitlines():
        if line.startswith(name + " "):
            return float(line.split(" ", 1)[1])
    return None


def _prometheus_up(base_url: str, timeout: float) -> float | None:
    query = urllib.parse.quote('up{job="postgres"}')
    url = base_url.rstrip("/") + "/api/v1/query?query=" + query
    with urllib.request.urlopen(url, timeout=timeout) as response:
        data = json.loads(response.read())
    result = data.get("data", {}).get("result", [])
    if not result:
        return None
    return float(result[0]["value"][1])


if __name__ == "__main__":
    raise SystemExit(main())
