"""investigation 테스트 대역: 메모리 저장소(PostgreSQL 조건부 갱신과 같은 규칙), 고정 응답 LLM."""

from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from incident_intelligence.investigation.application.ports import Completion, LanguageModelUnavailableError
from incident_intelligence.investigation.domain.investigation import (
    InvalidTransitionError,
    Investigation,
    InvestigationStatus,
    InvestigationStep,
    StatusTransition,
)


class InMemoryInvestigationRepository:
    def __init__(self) -> None:
        self.items: dict[UUID, Investigation] = {}
        self.steps: list[InvestigationStep] = []
        self.transitions: list[StatusTransition] = []
        self.fail_renew = False

    def add(self, investigation: Investigation) -> None:
        self.items[investigation.investigation_id] = investigation
        self._history(
            investigation.investigation_id, None, investigation.status, "created", investigation.created_at
        )

    def get(self, investigation_id: UUID) -> Investigation | None:
        return self.items.get(investigation_id)

    def acquire(
        self, investigation_id: UUID, owner: str, now: datetime, ttl: timedelta
    ) -> Investigation | None:
        current = self.items.get(investigation_id)
        if current is None or current.status is not InvestigationStatus.PENDING:
            return None
        started = current.start(owner, now, ttl)
        self.items[investigation_id] = started
        self._history(
            investigation_id, InvestigationStatus.PENDING, InvestigationStatus.RUNNING, "lease", now
        )
        return started

    def renew(self, investigation_id: UUID, owner: str, now: datetime, ttl: timedelta) -> bool:
        if self.fail_renew:
            return False
        try:
            self.items[investigation_id] = self.items[investigation_id].renew(owner, now, ttl)
        except InvalidTransitionError:
            return False
        return True

    def finish(
        self,
        investigation_id: UUID,
        owner: str,
        status: InvestigationStatus,
        decision: Mapping[str, Any],
        now: datetime,
    ) -> bool:
        try:
            self.items[investigation_id] = self.items[investigation_id].finish(owner, status, decision, now)
        except InvalidTransitionError:
            return False
        self._history(investigation_id, InvestigationStatus.RUNNING, status, str(decision.get("reason")), now)
        return True

    def release_expired(self, now: datetime) -> list[UUID]:
        released = []
        for investigation_id, item in self.items.items():
            if item.status is InvestigationStatus.RUNNING and item.lease and item.lease.is_expired(now):
                self.items[investigation_id] = item.release_expired(now)
                self._history(
                    investigation_id, InvestigationStatus.RUNNING, InvestigationStatus.PENDING, "expired", now
                )
                released.append(investigation_id)
        return released

    def add_step(self, step: InvestigationStep) -> None:
        if any(
            (s.investigation_id, s.attempt, s.seq) == (step.investigation_id, step.attempt, step.seq)
            for s in self.steps
        ):
            raise AssertionError("duplicate step key")
        self.steps.append(step)

    def list_steps(self, investigation_id: UUID) -> list[InvestigationStep]:
        return sorted(
            (s for s in self.steps if s.investigation_id == investigation_id),
            key=lambda s: (s.attempt, s.seq),
        )

    def list_transitions(self, investigation_id: UUID) -> list[StatusTransition]:
        return [t for t in self.transitions if t.investigation_id == investigation_id]

    def list_pending(self, label: str | None = None) -> list[Investigation]:
        return [
            item
            for item in self.items.values()
            if item.status is InvestigationStatus.PENDING and (label is None or item.label == label)
        ]

    def list_investigations(self, label: str | None = None) -> list[Investigation]:
        return [item for item in self.items.values() if label is None or item.label == label]

    def _history(
        self,
        investigation_id: UUID,
        from_status: InvestigationStatus | None,
        to_status: InvestigationStatus,
        reason: str,
        now: datetime,
    ) -> None:
        self.transitions.append(StatusTransition(investigation_id, from_status, to_status, reason, now))


UNAVAILABLE = object()


class FixedResponseLanguageModel:
    """고정 응답 목록을 차례로 반환. UNAVAILABLE 항목 = 호출 실패. 목록 소진 시 마지막 응답 반복."""

    name = "scripted-test-model"

    def __init__(self, *responses: object, tokens: int = 100) -> None:
        self.responses = list(responses)
        self.tokens = tokens
        self.calls: list[list[dict[str, str]]] = []

    def complete(self, messages: Sequence[Mapping[str, str]]) -> Completion:
        self.calls.append([dict(m) for m in messages])
        index = min(len(self.calls), len(self.responses)) - 1
        response = self.responses[index]
        if response is UNAVAILABLE:
            raise LanguageModelUnavailableError("scripted unavailable")
        assert isinstance(response, str)
        return Completion(response, self.tokens)
