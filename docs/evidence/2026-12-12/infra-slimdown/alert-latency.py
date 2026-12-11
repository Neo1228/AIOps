"""Alertmanager API 주입 -> alert-sink 도착까지 지연 측정. 사용: alert-latency.py <runs> [alertmanager_url]"""

import json
import sys
import time
import urllib.request
import uuid
from datetime import UTC, datetime

runs = int(sys.argv[1])
am = (sys.argv[2] if len(sys.argv) > 2 else "http://127.0.0.1:19093").rstrip("/")
sink = "http://127.0.0.1:18085"
results = []
for _i in range(runs):
    name = "LatencyProbe" + uuid.uuid4().hex[:8]
    alert = [
        {
            "labels": {"alertname": name, "severity": "warning", "service": "chat-api"},
            "annotations": {"summary": "latency probe"},
            "startsAt": datetime.now(UTC).isoformat(),
        }
    ]
    t0 = time.monotonic()
    req = urllib.request.Request(
        am + "/api/v2/alerts",
        data=json.dumps(alert).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    status = urllib.request.urlopen(req, timeout=10).status
    seen = None
    while time.monotonic() - t0 < 120:
        records = json.load(urllib.request.urlopen(sink + "/alerts?limit=200", timeout=10))["alerts"]
        if any(r.get("labels", {}).get("alertname") == name and r.get("status") == "firing" for r in records):
            seen = time.monotonic() - t0
            break
        time.sleep(0.5)
    results.append(
        {
            "alertname": name,
            "post_status": status,
            "delivery_seconds": None if seen is None else round(seen, 1),
        }
    )
    print(json.dumps(results[-1]), flush=True)
ok = [r["delivery_seconds"] for r in results if r["delivery_seconds"] is not None]
print(
    json.dumps(
        {"runs": runs, "delivered": len(ok), "min": min(ok) if ok else None, "max": max(ok) if ok else None}
    )
)
