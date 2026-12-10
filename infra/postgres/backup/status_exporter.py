"""PostgreSQL 백업 상태 exporter.

`/backups/<timestamp>/manifest.json`을 읽어 마지막 성공 시각·나이·DB별 크기를 노출한다.
"""

from __future__ import annotations

import argparse
import json
import os
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

BACKUP_DIR = Path("/backups")
DEFAULT_PORT = 9188
# 비어 있으면 평면 배치(`<root>/<timestamp>`, 라벨 없음). 값이 있으면 `<root>/<set>/<timestamp>`를 set 라벨로 노출
BACKUP_SETS: tuple[str, ...] = tuple(os.environ.get("BACKUP_SETS", "").split())
# 호스트 파일 시스템을 VM에 노출하는 파일 시스템 형식. 이 위의 백업은 Docker 디스크 삭제에서 살아남는다 (ADR-0075)
OFF_VM_DISK_FSTYPES = frozenset({"virtiofs", "9p", "fuse.sshfs", "nfs", "nfs4", "cifs", "smb3"})


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/healthz":
            self._send(200, "ok\n", "text/plain")
            return
        if self.path != "/metrics":
            self._send(404, "not found\n", "text/plain")
            return
        body = _metrics_sets(BACKUP_DIR, BACKUP_SETS) if BACKUP_SETS else _metrics(BACKUP_DIR)
        self._send(200, body, "text/plain; version=0.0.4")

    def log_message(self, format: str, *args: object) -> None:
        return

    def _send(self, status: int, body: str, content_type: str) -> None:
        data = body.encode()
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def _filesystem_metrics(root: Path) -> list[str]:
    lines = [
        "# HELP aiops_postgres_backup_filesystem_available_bytes 백업 파일 시스템의 비특권 사용자 가용 용량",
        "# TYPE aiops_postgres_backup_filesystem_available_bytes gauge",
        "# HELP aiops_postgres_backup_filesystem_capacity_bytes 백업 파일 시스템 전체 용량",
        "# TYPE aiops_postgres_backup_filesystem_capacity_bytes gauge",
    ]
    try:
        stats = os.statvfs(root)
    except OSError:
        return lines
    lines.insert(2, f"aiops_postgres_backup_filesystem_available_bytes {stats.f_bavail * stats.f_frsize}")
    lines.append(f"aiops_postgres_backup_filesystem_capacity_bytes {stats.f_blocks * stats.f_frsize}")
    return lines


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
    lines += _filesystem_metrics(root)
    if latest:
        for database in latest["databases"]:
            name = database.get("database", "unknown")
            size = int(database.get("size_bytes", 0))
            lines += [
                f'aiops_postgres_backup_size_bytes{{database="{name}"}} {size}',
            ]
        lines.append(f"aiops_postgres_backup_files_total {len(latest['databases'])}")
    return "\n".join(lines) + "\n"


def _mount_fstype(path: Path, mountinfo: Path = Path("/proc/self/mountinfo")) -> str:
    """path를 포함하는 가장 긴 마운트 지점의 파일 시스템 형식. 알 수 없으면 `unknown`."""
    best_point, best_type = "", "unknown"
    target = str(path)
    try:
        lines = mountinfo.read_text(encoding="utf-8").splitlines()
    except OSError:
        return best_type
    for line in lines:
        head, _, tail = line.partition(" - ")
        fields = head.split()
        if len(fields) < 5 or not tail:
            continue
        point = fields[4]
        if (target == point or target.startswith(point.rstrip("/") + "/")) and len(point) >= len(best_point):
            best_point, best_type = point, tail.split()[0]
    return best_type


def _metrics_sets(root: Path, sets: tuple[str, ...], mountinfo: Path = Path("/proc/self/mountinfo")) -> str:
    """백업 set(`<root>/<set>`)별 지표. 백업이 없는 set은 last_success 0·age -1로 노출해 Missing 알림이 발화한다."""
    now = time.time()
    fstype = _mount_fstype(root, mountinfo)
    last_success: list[str] = []
    ages: list[str] = []
    sizes: list[str] = []
    files: list[str] = []
    for name in sets:
        latest = _latest_manifest(root / name)
        stamp = latest["timestamp"] if latest else 0
        age = round(now - latest["timestamp"], 3) if latest else -1
        last_success.append(f'aiops_postgres_backup_last_success_timestamp_seconds{{set="{name}"}} {stamp}')
        ages.append(f'aiops_postgres_backup_age_seconds{{set="{name}"}} {age}')
        if latest:
            for database in latest["databases"]:
                db = database.get("database", "unknown")
                size = int(database.get("size_bytes", 0))
                sizes.append(f'aiops_postgres_backup_size_bytes{{set="{name}",database="{db}"}} {size}')
            files.append(f'aiops_postgres_backup_files_total{{set="{name}"}} {len(latest["databases"])}')
    lines = [
        "# HELP aiops_postgres_backup_last_success_timestamp_seconds 마지막 성공 백업 시각",
        "# TYPE aiops_postgres_backup_last_success_timestamp_seconds gauge",
        *last_success,
        "# HELP aiops_postgres_backup_age_seconds 마지막 성공 백업 후 경과 초",
        "# TYPE aiops_postgres_backup_age_seconds gauge",
        *ages,
        "# HELP aiops_postgres_backup_size_bytes 최신 백업의 DB별 암호화 dump 크기",
        "# TYPE aiops_postgres_backup_size_bytes gauge",
        *sizes,
        "# HELP aiops_postgres_backup_files_total 최신 백업의 dump 파일 수",
        "# TYPE aiops_postgres_backup_files_total gauge",
        *files,
        "# HELP aiops_postgres_backup_expected_sets 설정된 백업 set 수. 성공한 set 수와 비교해 누락 set을 탐지한다",
        "# TYPE aiops_postgres_backup_expected_sets gauge",
        f"aiops_postgres_backup_expected_sets {len(sets)}",
    ]
    lines += _filesystem_metrics(root)
    off_disk = 1 if fstype in OFF_VM_DISK_FSTYPES else 0
    lines += [
        "# HELP aiops_postgres_backup_off_vm_disk 백업 디렉터리가 호스트 파일 시스템(VM 디스크 밖)이면 1",
        "# TYPE aiops_postgres_backup_off_vm_disk gauge",
        f'aiops_postgres_backup_off_vm_disk{{fstype="{fstype}"}} {off_disk}',
    ]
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
