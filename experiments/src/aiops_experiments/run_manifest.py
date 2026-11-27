"""관측 쪽 실행 요약(run.json). 중립 정보만 기록: 구간 id·시각, 부하 조건, 기록 건수.

시나리오 ID, 단계 이름, 주입 메커니즘·파라미터, 무효 입력 비율 기록 금지 (AGENTS.md R4).
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path

from aiops_experiments.loadgen.domain.schedule import LoadSchedule

MANIFEST_FILE_NAME = "run.json"


def write_manifest(
    run_dir: Path,
    run_id: str,
    schedule: LoadSchedule,
    seed: int,
    target_url: str,
    started_at: datetime,
    ended_at: datetime,
    record_count: int,
) -> Path:
    manifest = {
        "run_id": run_id,
        "started_at": started_at.isoformat(timespec="milliseconds"),
        "ended_at": ended_at.isoformat(timespec="milliseconds"),
        "load": {"rps": schedule.rps, "seed": seed, "target": target_url},
        "windows": [
            {
                "window": window.window_id,
                "start": (started_at + timedelta(seconds=window.start_seconds)).isoformat(
                    timespec="milliseconds"
                ),
                "end": (started_at + timedelta(seconds=window.end_seconds)).isoformat(
                    timespec="milliseconds"
                ),
            }
            for window in schedule.windows
        ],
        "record_count": record_count,
    }
    path = run_dir / MANIFEST_FILE_NAME
    path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path
