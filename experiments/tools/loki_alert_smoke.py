"""Loki ruler 로그 알림 스모크.

합성 로그를 Loki에 push하고 ruler→Alertmanager→alert-sink 전달을 확인한다.
"""

from __future__ import annotations

import argparse
import json
import time
import urllib.request
import uuid
from datetime import UTC, datetime

DEFAULT_TIMEOUT_SECONDS = 10


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--loki-url", default="http://127.0.0.1:3100")
    parser.add_argument("--sink-url", default="http://127.0.0.1:18085")
    parser.add_argument("--alertname", default="ChatApiOutcomeUnknown")
    parser.add_argument("--wait", type=float, default=90.0)
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT_SECONDS)
    args = parser.parse_args()
    now = datetime.now(UTC).isoformat()
    job = "loki-alert-smoke-" + uuid.uuid4().hex[:8]
    payload = {
        "streams": [
            {
                "stream": {"service": "chat-api", "job": job},
                "values": [
                    [
                        str(time.time_ns()),
                        f"assistant_message_outcome_unknown smoke {now}",
                    ]
                ],
            }
        ]
    }
    try:
        status = _post(
            args.loki_url.rstrip("/") + "/loki/api/v1/push",
            payload,
            args.timeout,
        )
        record, elapsed = _wait_for_alert(args, job, args.wait)
    except (OSError, ValueError, json.JSONDecodeError) as error:
        print(json.dumps({"ok": False, "error": str(error)}, ensure_ascii=False))
        return 2
    print(
        json.dumps(
            {
                "ok": status == 204 and record is not None,
                "push_status": status,
                "alertname": args.alertname,
                "delivery_seconds": round(elapsed, 3),
                "labels": record.get("labels") if record else None,
            },
            ensure_ascii=False,
        )
    )
    return 0 if status == 204 and record is not None else 1


def _wait_for_alert(args: argparse.Namespace, job: str, wait: float) -> tuple[dict | None, float]:
    deadline = time.monotonic() + wait
    started = time.monotonic()
    while time.monotonic() < deadline:
        records = _get(
            args.sink_url.rstrip("/") + "/alerts?limit=50",
            args.timeout,
        ).get("alerts", [])
        for record in records:
            labels = record.get("labels", {})
            if (
                labels.get("alertname") == args.alertname
                and labels.get("source") == "loki"
                and labels.get("job") == job
            ):
                return record, time.monotonic() - started
        time.sleep(1)
    return None, time.monotonic() - started


def _post(url: str, payload: dict[str, object], timeout: float) -> int:
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.status


def _get(url: str, timeout: float) -> dict:
    with urllib.request.urlopen(url, timeout=timeout) as response:
        return json.loads(response.read())


if __name__ == "__main__":
    raise SystemExit(main())
