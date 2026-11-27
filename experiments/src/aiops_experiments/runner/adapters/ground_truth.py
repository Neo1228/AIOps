"""정답 파일 (evaluation/ground-truth/<run_id>.json). 분석 Agent 접근 금지 (AGENTS.md R4).

사건마다 파일 전체를 원자적으로 다시 기록 → 실행기 비정상 종료 시에도 마지막 사건까지 보존.
실행기 로그(`runner_log`)도 이 파일 한정 (docs/guides/experiments.md 정답 누출 경로 5).
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


class GroundTruthFile:
    def __init__(
        self,
        path: Path,
        initial: dict[str, Any],
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            raise FileExistsError(f"ground truth already exists: {path}")
        self.path = path
        self._now = now
        self._document: dict[str, Any] = {**initial, "events": [], "runner_log": []}
        self._flush()

    def record(self, event: str, **detail: Any) -> None:
        at = self._now().isoformat(timespec="milliseconds")
        self._document["events"].append({"at": at, "event": event, **detail})
        fields = " ".join(f"{key}={json.dumps(value, ensure_ascii=False)}" for key, value in detail.items())
        self._document["runner_log"].append(f"{at} {event} {fields}".rstrip())
        self._flush()

    def update(self, **fields: Any) -> None:
        self._document.update(fields)
        self._flush()

    @property
    def document(self) -> dict[str, Any]:
        return self._document

    def _flush(self) -> None:
        temporary = self.path.with_suffix(".json.tmp")
        temporary.write_text(
            json.dumps(self._document, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        os.replace(temporary, self.path)
