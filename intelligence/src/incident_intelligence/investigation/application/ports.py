"""investigation 포트: 실행 상태 저장소, 언어 모델, 조회 도구, 운영 경험 조회."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Protocol
from uuid import UUID

from incident_intelligence.investigation.domain.context import InvestigationContext
from incident_intelligence.investigation.domain.finding import Finding
from incident_intelligence.investigation.domain.investigation import (
    Investigation,
    InvestigationStatus,
    InvestigationStep,
    StatusTransition,
)
from incident_intelligence.investigation.domain.knowledge_hint import KnowledgeHint, KnowledgeMode


class InvestigationRepository(Protocol):
    def add(self, investigation: Investigation) -> None:
        """새 Investigation(PENDING)과 최초 전이 이력 저장."""
        ...

    def get(self, investigation_id: UUID) -> Investigation | None: ...

    def acquire(
        self, investigation_id: UUID, owner: str, now: datetime, ttl: timedelta
    ) -> Investigation | None:
        """PENDING → RUNNING (조건부). 다른 실행이 먼저 획득했거나 PENDING 아니면 None."""
        ...

    def renew(self, investigation_id: UUID, owner: str, now: datetime, ttl: timedelta) -> bool:
        """같은 소유자·만료 전 RUNNING만 lease 연장. 실패 = lease 상실."""
        ...

    def finish(
        self,
        investigation_id: UUID,
        owner: str,
        status: InvestigationStatus,
        decision: Mapping[str, Any],
        now: datetime,
    ) -> bool:
        """같은 소유자·만료 전 RUNNING → 종료 상태. 실패 = lease 상실(복구 대상)."""
        ...

    def release_expired(self, now: datetime) -> list[UUID]:
        """lease 만료 RUNNING 전부 → PENDING (전이 이력 기록)."""
        ...

    def add_step(self, step: InvestigationStep) -> None: ...

    def list_steps(self, investigation_id: UUID) -> list[InvestigationStep]:
        """(attempt, seq) 오름차순."""
        ...

    def list_transitions(self, investigation_id: UUID) -> list[StatusTransition]: ...

    def list_pending(self, label: str | None = None) -> list[Investigation]:
        """생성 시각 순. label 지정 시 해당 묶음만 (복구 재실행 범위 한정)."""
        ...

    def list_investigations(self, label: str | None = None) -> list[Investigation]:
        """생성 시각 순. label 지정 시 해당 묶음만."""
        ...


@dataclass(frozen=True)
class Completion:
    content: str
    tokens: int


class LanguageModelUnavailableError(Exception):
    """LLM 호출 실패 (연결 실패, 5xx, timeout, 응답 형식 오류)."""


class LanguageModel(Protocol):
    @property
    def name(self) -> str: ...

    def complete(self, messages: Sequence[Mapping[str, str]]) -> Completion:
        """chat 메시지 → 응답 본문과 사용 토큰. 실패 시 LanguageModelUnavailableError."""
        ...


class ToolDataAbsentError(Exception):
    """조회 성공, 대상 데이터 부재 (예: trace 없음). 재시도 없음, 누락 근거로 기록."""


class Tool(Protocol):
    """읽기 전용 조회 도구. args는 `args_schema` 통과 값만 전달."""

    @property
    def name(self) -> str: ...

    @property
    def description(self) -> str: ...

    @property
    def args_schema(self) -> Mapping[str, Any]: ...

    def run(self, context: InvestigationContext, args: Mapping[str, Any]) -> list[Finding]: ...


class KnowledgeSource(Protocol):
    """승인된 지식 조회 (구현: `knowledge` 기능). 승인(APPROVED) 항목만 반환."""

    def retrieve(self, context: InvestigationContext, mode: KnowledgeMode) -> list[KnowledgeHint]:
        """Context 서명과 유사한 지식 (방식의 종류만, 유사도 내림차순). 없음 = 빈 목록."""
        ...
