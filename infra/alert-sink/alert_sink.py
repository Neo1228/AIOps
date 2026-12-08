"""Alertmanager webhook 수신기.

POST /alerts에 Alertmanager webhook JSON을 받아 JSONL로 저장하고,
GET /alerts로 최근 알림을 반환한다. 로컬 검증용 실제 수신기다.
"""

from __future__ import annotations

import argparse
import json
import threading
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

LOCK = threading.Lock()
ALERTS: list[dict[str, object]] = []
MAX_ALERTS = 200


class Handler(BaseHTTPRequestHandler):
    data_path: Path | None = None

    def do_POST(self) -> None:  # noqa: N802
        if urlparse(self.path).path != "/alerts":
            self._send(404, {"error": "not found"})
            return
        length = int(self.headers.get("Content-Length", "0"))
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except json.JSONDecodeError:
            self._send(400, {"error": "invalid json"})
            return
        received_at = datetime.now(UTC).isoformat()
        alerts = body.get("alerts", [])
        records = [
            {
                "received_at": received_at,
                "status": alert.get("status"),
                "labels": alert.get("labels", {}),
                "annotations": alert.get("annotations", {}),
                "startsAt": alert.get("startsAt"),
                "endsAt": alert.get("endsAt"),
                "generatorURL": alert.get("generatorURL"),
            }
            for alert in alerts
        ]
        with LOCK:
            ALERTS.extend(records)
            del ALERTS[:-MAX_ALERTS]
            if self.data_path is not None:
                self.data_path.parent.mkdir(parents=True, exist_ok=True)
                with self.data_path.open("a", encoding="utf-8") as handle:
                    for record in records:
                        handle.write(json.dumps(record, ensure_ascii=False) + "\n")
        self._send(202, {"received": len(records)})

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path == "/healthz":
            self._send(200, {"ok": True})
            return
        if parsed.path == "/alerts":
            limit = int(parse_qs(parsed.query).get("limit", ["50"])[0])
            with LOCK:
                records = ALERTS[-max(1, min(limit, MAX_ALERTS)) :]
            self._send(200, {"count": len(records), "alerts": records})
            return
        self._send(404, {"error": "not found"})

    def log_message(self, format: str, *args: object) -> None:
        return

    def _send(self, status: int, payload: dict[str, object]) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--data", type=Path, default=Path("/data/alerts.jsonl"))
    args = parser.parse_args()
    Handler.data_path = args.data
    server = ThreadingHTTPServer(("0.0.0.0", args.port), Handler)
    server.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
