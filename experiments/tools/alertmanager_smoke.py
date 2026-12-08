"""Alertmanager → webhook sink 스모크.

서로 다른 alertname 2건을 Alertmanager API에 주입하고 sink 수신을 확인한다.
"""

from __future__ import annotations

import argparse
import json
import time
import urllib.request
from datetime import UTC, datetime

DEFAULT_TIMEOUT_SECONDS = 10


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--alertmanager-url", default="http://127.0.0.1:19093")
    parser.add_argument("--sink-url", default="http://127.0.0.1:18085")
    parser.add_argument("--wait", type=float, default=20.0)
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT_SECONDS)
    args = parser.parse_args()
    now = datetime.now(UTC).isoformat()
    alerts = [
        {
            "labels": {
                "alertname": "SmokeAlertA",
                "severity": "warning",
                "service": "chat-api",
            },
            "annotations": {"summary": "smoke A"},
            "startsAt": now,
        },
        {
            "labels": {
                "alertname": "SmokeAlertB",
                "severity": "critical",
                "service": "llm-gateway",
            },
            "annotations": {"summary": "smoke B"},
            "startsAt": now,
        },
    ]
    status = _post(
        args.alertmanager_url.rstrip("/") + "/api/v2/alerts",
        alerts,
        args.timeout,
    )
    deadline = time.monotonic() + args.wait
    records: list[dict[str, object]] = []
    while time.monotonic() < deadline:
        records = _get(
            args.sink_url.rstrip("/") + "/alerts?limit=20",
            args.timeout,
        ).get("alerts", [])
        names = {record.get("labels", {}).get("alertname") for record in records}
        if {"SmokeAlertA", "SmokeAlertB"} <= names:
            break
        time.sleep(1)
    names = {record.get("labels", {}).get("alertname") for record in records}
    ok = status == 200 and {"SmokeAlertA", "SmokeAlertB"} <= names
    print(
        json.dumps(
            {
                "ok": ok,
                "post_status": status,
                "received": len(records),
                "alertnames": sorted(str(name) for name in names),
            },
            ensure_ascii=False,
        )
    )
    return 0 if ok else 1


def _post(url: str, payload: list[dict[str, object]], timeout: float) -> int:
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.status


def _get(url: str, timeout: float) -> dict[str, object]:
    with urllib.request.urlopen(url, timeout=timeout) as response:
        return json.loads(response.read())


if __name__ == "__main__":
    raise SystemExit(main())
