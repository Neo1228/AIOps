"""PostgreSQL 백업 상태 exporter.

`/backups/<timestamp>/manifest.json`을 읽어 마지막 성공 시각·나이·DB별 크기를 노출한다.
"""

from __future__ import annotations

import argparse
import json
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

BACKUP_DIR = Path("/backups")
DEFAULT_PORT = 9188


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/healthz":
            self._send(200, "ok\n", "text/plain")
            return
        if self.path != "/metrics":
            self._send(404, "not found\n", "text/plain")
            return
        self._send(200, _metrics(BACKUP_DIR), "text/plain; version=0.0.4")

    def log_message(self, format: str, *args: object) -> None:
        return

    def _send(self, status: int, body: str, content_type: str) -> None:
        data = body.encode()
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def _metrics(root: Path) -> str:
    now = time.time()
    latest = _latest_manifest(root)
    lines = [
        "# HELP aiops_postgres_backup_last_success_timestamp_seconds 마지막 성공 백업 시각",
        "# TYPE aiops_postgres_backup_last_success_timestamp_seconds gauge",
        f"aiops_postgres_backup_last_success_timestamp_seconds {latest['timestamp'] if latest else 0}",
        "# HELP aiops_postgres_backup_age_seconds 마지막 성공 백업 후 경과 초",
        "# TYPE aiops_postgres_backup_age_seconds gauge",
        f"aiops_postgres_backup_age_seconds {round(now - latest['timestamp'], 3) if latest else -1}",
    ]
    if latest:
        for database in latest["databases"]:
            name = database.get("database", "unknown")
            size = int(database.get("size_bytes", 0))
            lines += [
                f'aiops_postgres_backup_size_bytes{{database="{name}"}} {size}',
            ]
        lines.append(f"aiops_postgres_backup_files_total {len(latest['databases'])}")
    return "\n".join(lines) + "\n"


def _latest_manifest(root: Path) -> dict | None:
    candidates = sorted(
        (path for path in root.glob("*/manifest.json") if path.is_file()),
        key=lambda path: path.parent.name,
        reverse=True,
    )
    for path in candidates:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            finished = data.get("finished_at")
            if not finished:
                continue
            timestamp = datetime.fromisoformat(finished.replace("Z", "+00:00")).timestamp()
            return {"timestamp": round(timestamp, 3), "databases": data.get("databases", [])}
        except (OSError, ValueError, json.JSONDecodeError):
            continue
    return None


def main() -> int:
    global BACKUP_DIR
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--backup-dir", type=Path, default=BACKUP_DIR)
    args = parser.parse_args()
    BACKUP_DIR = args.backup_dir
    ThreadingHTTPServer(("0.0.0.0", args.port), Handler).serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
