"""실행별 변경 기록 `experiments/runs/<run_id>/changes.jsonl` (계약: contracts/events/configuration-change.v1.schema.json).

- 관측 데이터: 실행기가 대상 설정을 바꿀 때마다 1줄(사전 조건 적용·복원, 설정 변경 주입·해제, 무관 변경 적용·복원)
- 원인 여부·주입 구분·시나리오 정보 미기록. 원인 변경과 무관 변경은 같은 형식·같은 행위자 (AGENTS.md R4)
- 실행 시작 시 빈 파일 생성: 파일 부재(기록 도입 전 실행)와 변경 0건 구분
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

CHANGE_LOG_FILE = "changes.jsonl"
SSM_PARAMETER_KIND = "ssm-parameter"
RUNNER_ACTOR = "experiment-runner"
# 경로 규칙 /aiops/target/<service>/<kebab-key> (docs/architecture/target-system.md §9)
TARGET_PARAMETER = re.compile(r"^/aiops/target/(?P<service>[a-z0-9-]+)/[a-z0-9-]+$")


def target_service_of(name: str) -> str:
    match = TARGET_PARAMETER.match(name)
    if match is None:
        raise ValueError(f"SSM parameter outside /aiops/target/<service>/<key>: {name}")
    return match.group("service")


def change_record(
    name: str, previous_value: str | None, new_value: str, version: int | None, changed_at: datetime
) -> dict[str, Any]:
    """계약 필드 순서의 변경 1건. version 0·None = 응답에 버전 없음."""
    return {
        "changed_at": changed_at.astimezone(UTC).isoformat(timespec="milliseconds"),
        "target_service": target_service_of(name),
        "kind": SSM_PARAMETER_KIND,
        "key": name,
        "previous_value": previous_value,
        "new_value": new_value,
        "version": version or None,
        "actor": RUNNER_ACTOR,
    }


class ChangeLogFile:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch(exist_ok=True)
        self.path = path

    def record(
        self, name: str, previous_value: str | None, new_value: str, version: int | None, changed_at: datetime
    ) -> None:
        line = json.dumps(
            change_record(name, previous_value, new_value, version, changed_at), ensure_ascii=False
        )
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")


def original_values(records: Iterable[Mapping[str, Any]]) -> dict[str, str | None]:
    """변경 기록 → 항목별 실행 전 값(항목의 첫 기록 `previous_value`). 실행 종료 후 복원 독립 확인 기준."""
    originals: dict[str, str | None] = {}
    for record in records:
        originals.setdefault(str(record["key"]), record["previous_value"])
    return originals
