"""설정 변경 기록 1건 (P3-01, 계약: contracts/events/configuration-change.v1.schema.json).

출처 2개(실행별 변경 기록 `changes.jsonl`, SSM `GetParameterHistory`)가 같은 변경을 각각 기록 → 같은 변경 판정으로 1건 저장.

| 같은 변경 판정 | 조건 |
| --- | --- |
| 버전 양쪽 있음 | kind·key·version 일치 + 시각 차 ≤ `SAME_VERSION_TOLERANCE` (에뮬레이터 재생성 후 버전 재사용 구분) |
| 버전 한쪽 이상 없음 | kind·key·변경 후 값 일치 + 시각 차 ≤ `UNVERSIONED_TOLERANCE` |
"""

import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from uuid import UUID

# 경로 규칙 /aiops/target/<service>/<kebab-key> (docs/architecture/target-system.md §9)
TARGET_PARAMETER = re.compile(r"^/aiops/target/(?P<service>[a-z0-9-]+)/[a-z0-9-]+$")
# 실행기 기록 시각(PutParameter 응답 수신)과 SSM LastModifiedDate 차이 흡수
SAME_VERSION_TOLERANCE = timedelta(seconds=60)
UNVERSIONED_TOLERANCE = timedelta(seconds=1)


class ChangeKind(StrEnum):
    SSM_PARAMETER = "ssm-parameter"


class ChangeSource(StrEnum):
    RUN_CHANGE_LOG = "RUN_CHANGE_LOG"  # experiments/runs/<run_id>/changes.jsonl
    SSM_PARAMETER_HISTORY = "SSM_PARAMETER_HISTORY"  # SSM GetParameterHistory


def target_service_of(name: str) -> str | None:
    """SSM 파라미터 이름 → 대상 서비스. 경로 규칙 밖이면 None."""
    match = TARGET_PARAMETER.match(name)
    return match.group("service") if match else None


@dataclass(frozen=True)
class ChangeEvent:
    change_id: UUID
    kind: ChangeKind
    target_service: str
    key: str
    previous_value: str | None
    new_value: str
    version: int | None
    changed_at: datetime
    actor: str | None
    source: ChangeSource
    source_ref: str

    def __post_init__(self) -> None:
        if not self.target_service or not self.key:
            raise ValueError("target_service·key 필수")
        if self.version is not None and self.version < 1:
            raise ValueError("version은 1 이상 또는 None")
        if self.changed_at.tzinfo is None:
            raise ValueError("changed_at은 시간대 필수")

    def is_same_change(self, other: "ChangeEvent") -> bool:
        if (self.kind, self.key) != (other.kind, other.key):
            return False
        gap = abs(self.changed_at - other.changed_at)
        if self.version is not None and other.version is not None:
            return self.version == other.version and gap <= SAME_VERSION_TOLERANCE
        return self.new_value == other.new_value and gap <= UNVERSIONED_TOLERANCE
