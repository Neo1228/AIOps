"""실행(run) 식별자.

형식 `r-YYYYMMDD-xxxx` (xxxx: 무작위 16진수 4자리). 시나리오·메커니즘 정보 미포함 (AGENTS.md R4,
docs/guides/experiments.md 정답 누출 경로 3).
"""

from __future__ import annotations

import re
import secrets
from datetime import UTC, datetime
from pathlib import Path

RUN_ID_PATTERN = re.compile(r"^r-\d{8}-[0-9a-f]{4}$")
_MAX_ATTEMPTS = 32


def new_run_id(now: datetime | None = None, token: str | None = None) -> str:
    day = (now or datetime.now(UTC)).astimezone(UTC).strftime("%Y%m%d")
    run_id = f"r-{day}-{token if token is not None else secrets.token_hex(2)}"
    if not RUN_ID_PATTERN.match(run_id):
        raise ValueError(f"invalid run id: {run_id}")
    return run_id


def allocate_run_dir(runs_dir: Path, now: datetime | None = None) -> tuple[str, Path]:
    """새 run_id와 실행 산출물 폴더 생성. 기존 폴더 재사용·덮어쓰기 금지 (AGENTS.md R10)."""
    runs_dir.mkdir(parents=True, exist_ok=True)
    for _ in range(_MAX_ATTEMPTS):
        run_id = new_run_id(now)
        run_dir = runs_dir / run_id
        try:
            run_dir.mkdir()
        except FileExistsError:
            continue
        return run_id, run_dir
    raise RuntimeError(f"run id allocation failed after {_MAX_ATTEMPTS} attempts in {runs_dir}")
