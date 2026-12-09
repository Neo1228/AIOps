#!/usr/bin/env python3
"""EXP-0093: Grafana 대시보드 aiops-target-system의 신규 panel(id 24~29)을 Grafana API로 조회해 실제 데이터 유무를 확인한다.
사용: python3 grafana-panel-check.py [panel_id ...]  (익명 Viewer, http://127.0.0.1:13000)"""

import json
import sys
import time
import urllib.request

BASE = "http://127.0.0.1:13000"
UID = "aiops-target-system"
ids = [int(a) for a in sys.argv[1:]] or [24, 25, 26, 27, 28, 29]


def call(path, body=None):
    req = urllib.request.Request(
        BASE + path,
        data=json.dumps(body).encode() if body else None,
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.load(r)


dash = call(f"/api/dashboards/uid/{UID}")["dashboard"]
panels = {p["id"]: p for p in dash["panels"]}
now = int(time.time() * 1000)
out = []
for pid in ids:
    p = panels.get(pid)
    if p is None:
        out.append({"panel_id": pid, "found": False})
        continue
    queries = [
        {
            "refId": t["refId"],
            "datasource": t["datasource"],
            "expr": t["expr"],
            "legendFormat": t.get("legendFormat", ""),
            "interval": "15s",
            "maxDataPoints": 120,
            "range": True,
            "instant": False,
        }
        for t in p["targets"]
    ]
    res = call("/api/ds/query", {"queries": queries, "from": str(now - 15 * 60 * 1000), "to": str(now)})
    series = 0
    points = 0
    for r in res["results"].values():
        for f in r.get("frames", []):
            series += 1
            points += len(f["data"]["values"][0]) if f["data"]["values"] else 0
    out.append({"panel_id": pid, "found": True, "title": p["title"], "series": series, "points": points})
print(json.dumps({"dashboard_uid": UID, "panels": out}, ensure_ascii=False, indent=1))
