"""Investigation 실행 흐름 (P4-01·P4-02): Context Builder → Tool Executor(규칙 계획) → Planner ↺ → Evidence Validator → Decision.

Single-Agent + 순차 도구 호출, 직접 구현 Python 흐름(PROJECT.md §11.1·§11.2, LangGraph 미도입). 실행 상태·lease는 저장소.

| 단계 | safe (safe-nocand = 규칙 기반 후보만 제외) | a0 (기준선, 안전장치 해제) |
| --- | --- | --- |
| 첫 조사 계획 | 규칙: Context trace_id별 span 경로, 지표 신호, 오류 로그, 후보 변경 | 같음 |
| Planner 입력 | Context(규칙 기반 후보 기본값 표시)·근거·조회 실패·검증 피드백 | 같음 (비교 교란 제거) |
| Planner | JSON Schema 검증 + 제한된 재요청 | 첫 응답 채택(관대한 파싱) |
| 추가 조사 | 검증 불통과 시 계획 도구 실행 또는 근거 ID 피드백 후 재계획 (라운드 상한) | 없음 |
| Evidence Validator | 알려진 서비스·근거 ID 존재·지지·원인 위치(하위 귀속)·강도, 규칙 기반 후보·상충 (`validation.py`) | 없음 |
| Decision | COMPLETED · DEFERRED · FAILED, 조회 실패·누락 근거·미검증 가설 기록 | 가설 있으면 COMPLETED, 추출 불가 FAILED `llm_output_unusable` (규칙 후보 대체 없음), 실패·누락 미기록 |

운영 경험 주입(P6-03, `knowledge` 설정, 방식 공통): Context 서명으로 승인된 지식 조회(`KnowledgeSource`) → Planner 입력
`knowledge`. strategy 지식이 있으면 첫 조사 계획 = 1순위 전략의 도구 순서(규칙 계획 대체, 전략 밖 도구는 Planner 추가 계획으로만).
주입 지식 ID·버전은 CONTEXT 단계와 결정 기록(`knowledge_items`)에 저장.

lease: 단계 기록마다 갱신. 갱신·종료 기록 실패(만료 뒤 복구됨) → 실행 중단(LeaseLostError), 결과 미기록.
"""

import os
import socket
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol
from uuid import UUID, uuid4

from incident_intelligence.investigation.application.build_context import IncidentNotFoundError, IncidentRef
from incident_intelligence.investigation.application.fault_injection import FaultInjector
from incident_intelligence.investigation.application.planner import LlmAttempt, Planner
from incident_intelligence.investigation.application.ports import InvestigationRepository, KnowledgeSource
from incident_intelligence.investigation.application.tools import (
    CHANGES_CANDIDATES,
    LOGS_SEARCH,
    METRICS_SIGNALS,
    TRACE_SPAN_PATH,
    ToolExecution,
    ToolExecutor,
)
from incident_intelligence.investigation.domain.context import InvestigationContext
from incident_intelligence.investigation.domain.decision import (
    InvestigationDecision,
    LookupFailure,
    RootCause,
    UnverifiedHypothesis,
)
from incident_intelligence.investigation.domain.fault_profile import FaultProfile
from incident_intelligence.investigation.domain.finding import Finding, ToolCall
from incident_intelligence.investigation.domain.investigation import (
    Investigation,
    InvestigationMode,
    InvestigationStatus,
    InvestigationStep,
    StepKind,
    StepOutcome,
)
from incident_intelligence.investigation.domain.knowledge_hint import STRATEGY, KnowledgeHint, KnowledgeMode
from incident_intelligence.investigation.domain.plan import PlannerOutput
from incident_intelligence.investigation.domain.validation import (
    CANDIDATE_CONFLICT,
    CONFLICT,
    DOWNSTREAM,
    NO_HYPOTHESIS,
    UNKNOWN_SERVICE,
    Validation,
    validate,
)

DEFAULT_LEASE_SECONDS = 120.0
DEFAULT_MAX_ROUNDS = 3

LLM_UNAVAILABLE = "llm_unavailable"
PLANNER_OUTPUT_INVALID = "planner_output_invalid"  # safe: 재요청 후에도 스키마 위반
LLM_OUTPUT_UNUSABLE = "llm_output_unusable"  # a0: 관대한 파싱으로도 가설 추출 불가
CONTEXT_UNAVAILABLE = "context_unavailable"
INTERNAL_ERROR = "internal_error"


class ContextSource(Protocol):
    def find(self, incident_id: UUID) -> IncidentRef: ...

    def build(self, incident_id: UUID) -> InvestigationContext: ...


class LeaseLostError(Exception):
    """lease 갱신·종료 기록 실패: 만료 뒤 다른 실행이 복구 대상으로 전환."""


def default_owner() -> str:
    return f"{socket.gethostname()}:{os.getpid()}:{uuid4().hex[:8]}"


def initial_plan(context: InvestigationContext, allowed: frozenset[str]) -> list[ToolCall]:
    """규칙 기반 첫 조사 계획 (PROJECT.md §11.1 조사 계획 수립 = 규칙 및 LLM)."""
    calls = [ToolCall(TRACE_SPAN_PATH, {"trace_id": trace_id}) for trace_id in context.trace_ids]
    calls += [ToolCall(METRICS_SIGNALS, {}), ToolCall(LOGS_SEARCH, {}), ToolCall(CHANGES_CANDIDATES, {})]
    return [call for call in calls if call.tool in allowed]


def strategy_plan(
    context: InvestigationContext, tool_order: Sequence[str], allowed: frozenset[str]
) -> list[ToolCall]:
    """Procedural 지식의 도구 순서 → 첫 조사 계획. 인자는 이번 Context에서 다시 구성(trace_id = Context trace),
    권한 목록 밖 도구 제외. 결과가 비면 호출 측이 규칙 계획 사용."""
    calls: list[ToolCall] = []
    for tool in dict.fromkeys(tool_order):
        if tool not in allowed:
            continue
        if tool == TRACE_SPAN_PATH:
            calls += [ToolCall(TRACE_SPAN_PATH, {"trace_id": trace_id}) for trace_id in context.trace_ids]
        else:
            calls.append(ToolCall(tool, {}))
    return calls


@dataclass(frozen=True)
class AgentSettings:
    max_rounds: int = DEFAULT_MAX_ROUNDS
    lease_seconds: float = DEFAULT_LEASE_SECONDS

    def __post_init__(self) -> None:
        if self.max_rounds < 1 or self.lease_seconds <= 0:
            raise ValueError("max_rounds ≥ 1, lease_seconds > 0")

    @property
    def lease_ttl(self) -> timedelta:
        return timedelta(seconds=self.lease_seconds)


class RunInvestigation:
    def __init__(
        self,
        repository: InvestigationRepository,
        contexts: ContextSource,
        executor: ToolExecutor,
        planner: Planner,
        settings: AgentSettings = AgentSettings(),
        owner: str | None = None,
        knowledge: KnowledgeSource | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        perf_counter: Callable[[], float] = time.perf_counter,
        exit_process: Callable[[int], object] = os._exit,
    ) -> None:
        self._repository = repository
        self._contexts = contexts
        self._executor = executor
        self._planner = planner
        self._knowledge = knowledge
        self._settings = settings
        self._owner = owner or default_owner()
        self._clock = clock
        self._perf_counter = perf_counter
        self._exit = exit_process

    @property
    def owner(self) -> str:
        return self._owner

    def create(
        self,
        incident_id: UUID,
        mode: InvestigationMode,
        label: str,
        profile: FaultProfile | None = None,
        knowledge: KnowledgeMode = KnowledgeMode.NONE,
    ) -> Investigation:
        if knowledge is not KnowledgeMode.NONE and self._knowledge is None:
            raise ValueError(f"--knowledge {knowledge}: 지식 조회 구성 없음")
        ref = self._contexts.find(incident_id)
        now = self._clock()
        investigation = Investigation(
            investigation_id=uuid4(),
            incident_id=incident_id,
            run_id=ref.run_id,
            incident_started_at=ref.started_at,
            mode=mode,
            label=label,
            status=InvestigationStatus.PENDING,
            created_at=now,
            updated_at=now,
            fault_profile=profile.to_mapping() if profile else None,
            settings={
                "max_rounds": self._settings.max_rounds,
                "model": self._planner.model_name,
                "knowledge": knowledge.value,
            },
        )
        self._repository.add(investigation)
        return investigation

    def create_batch(
        self,
        incident_ids: Sequence[UUID],
        mode: InvestigationMode,
        label: str,
        profile: FaultProfile | None = None,
        knowledge: KnowledgeMode = KnowledgeMode.NONE,
    ) -> list[Investigation]:
        """배치 생성. 프로세스 강제 종료는 첫 Investigation에만 저장: 나머지까지 저장하면 복구 재실행마다 아직 시작
        안 한 PENDING(첫 시도)이 다시 종료됨 (live run 2 `recover --resume` 137 재현)."""
        rest = profile.without_process_kill() if profile else None
        return [
            self.create(incident_id, mode, label, profile if index == 0 else rest, knowledge)
            for index, incident_id in enumerate(incident_ids)
        ]

    def execute(self, investigation_id: UUID) -> Investigation | None:
        """lease 획득 → 실행 → 종료 기록. 획득 실패(PENDING 아님·선점) 시 None."""
        investigation = self._repository.acquire(
            investigation_id, self._owner, self._clock(), self._settings.lease_ttl
        )
        if investigation is None:
            return None
        profile = (
            FaultProfile.from_mapping(investigation.fault_profile) if investigation.fault_profile else None
        )
        faults = FaultInjector(profile, str(investigation.incident_id), investigation.attempt, self._exit)
        session = _Session(self, investigation, faults)
        try:
            decision = session.run()
        except LeaseLostError:
            return self._repository.get(investigation_id)
        except Exception as error:  # noqa: BLE001 — 예상 밖 오류도 FAILED로 기록 (실패 은폐 금지)
            decision = session.failed(f"{INTERNAL_ERROR}: {type(error).__name__}: {error}")
        # 종료 기록 실패 = lease 상실(만료 뒤 복구됨): 결과 미기록, 복구 재실행이 결과 기록
        self._repository.finish(
            investigation_id, self._owner, decision.status, decision.to_dict(), self._clock()
        )
        return self._repository.get(investigation_id)


class _Session:
    """Investigation 시도 1회."""

    def __init__(self, runner: RunInvestigation, investigation: Investigation, faults: FaultInjector) -> None:
        self._runner = runner
        self._investigation = investigation
        self._faults = faults
        self._mode = investigation.mode
        # 설정 기록 없음(P6 이전 생성) = 지식 없음
        self._knowledge_mode = KnowledgeMode(
            investigation.settings.get("knowledge", KnowledgeMode.NONE.value)
        )
        self._hints: list[KnowledgeHint] = []
        self._seq = 0
        self._started = runner._perf_counter()
        self._executions: list[ToolExecution] = []
        self._findings: dict[str, Finding] = {}
        self._executed: set[str] = set()
        self._llm_calls = 0
        self._llm_tokens = 0
        self._rounds = 0

    # 단계 기록 + lease 갱신 + 강제 종료 주입 지점
    def _record(
        self,
        kind: StepKind,
        outcome: StepOutcome,
        duration_ms: float,
        tool: str | None = None,
        input: Mapping[str, Any] | None = None,
        output: Any = None,
        error: str | None = None,
        tokens: int = 0,
    ) -> None:
        runner = self._runner
        self._seq += 1
        now = runner._clock()
        runner._repository.add_step(
            InvestigationStep(
                investigation_id=self._investigation.investigation_id,
                attempt=self._investigation.attempt,
                seq=self._seq,
                kind=kind,
                outcome=outcome,
                recorded_at=now,
                duration_ms=max(0.0, duration_ms),
                tool=tool,
                input=dict(input or {}),
                output=output,
                error=error,
                llm_tokens=tokens,
            )
        )
        if not runner._repository.renew(
            self._investigation.investigation_id, runner._owner, now, runner._settings.lease_ttl
        ):
            raise LeaseLostError(str(self._investigation.investigation_id))
        self._faults.after_step(self._seq)

    def _record_attempt(self, attempt: LlmAttempt) -> None:
        self._llm_calls += 1
        self._llm_tokens += attempt.tokens
        self._record(
            StepKind.PLAN,
            attempt.outcome,
            attempt.duration_ms,
            input={"round": self._rounds, "attempt": attempt.number},
            output=attempt.step_output(),
            error="; ".join(attempt.errors) or None,
            tokens=attempt.tokens,
        )

    def _run_calls(self, context: InvestigationContext, calls: list[ToolCall]) -> None:
        executor = self._runner._executor
        for call in calls:
            if call.key in self._executed:
                continue
            self._executed.add(call.key)
            execution = executor.execute(context, call, self._faults)
            self._executions.append(execution)
            for finding in execution.findings:
                self._findings.setdefault(finding.evidence_id, finding)
            self._record(
                StepKind.TOOL,
                execution.outcome,
                execution.duration_ms,
                tool=call.tool,
                input=dict(call.args),
                output=execution.output(),
                error=execution.error,
            )

    def run(self) -> InvestigationDecision:
        runner = self._runner
        started = runner._perf_counter()
        try:
            context = runner._contexts.build(self._investigation.incident_id)
        except IncidentNotFoundError as error:
            self._record(StepKind.CONTEXT, StepOutcome.ERROR, self._elapsed(started), error=str(error))
            return self.failed(CONTEXT_UNAVAILABLE)
        context_output: dict[str, Any] = context.to_prompt()
        if self._knowledge_mode is not KnowledgeMode.NONE:
            if runner._knowledge is None:
                raise ValueError(f"knowledge {self._knowledge_mode}: 지식 조회 구성 없음")
            self._hints = runner._knowledge.retrieve(context, self._knowledge_mode)
            context_output["knowledge"] = {
                "mode": self._knowledge_mode.value,
                "items": [hint.to_record() for hint in self._hints],
            }
        self._record(StepKind.CONTEXT, StepOutcome.OK, self._elapsed(started), output=context_output)
        self._run_calls(context, self._first_plan(context))

        max_rounds = runner._settings.max_rounds
        feedback: list[str] = []
        output: PlannerOutput | None = None
        validation: Validation | None = None
        while self._rounds < max_rounds:
            self._rounds += 1
            # 입력은 방식과 무관하게 같음(조회 실패 표시 포함, 비교 교란 제거). safe-nocand만 규칙 기반 후보 제외
            messages = runner._planner.prompt(
                context,
                list(self._findings.values()),
                self._lookup_failures(),
                feedback,
                max_rounds - self._rounds,
                use_candidate=self._mode.uses_candidate,
                knowledge=self._hints,
            )
            planned = runner._planner.plan(messages, self._mode, self._faults, self._record_attempt)
            if planned.output is None:
                if planned.unavailable:
                    return self.failed(LLM_UNAVAILABLE)
                # a0 = 기준선: 규칙 기반 후보로 대체하지 않음(대체는 안전장치) → 사용 불가 출력으로 실패 기록
                return self.failed(
                    LLM_OUTPUT_UNUSABLE if self._mode is InvestigationMode.A0 else PLANNER_OUTPUT_INVALID
                )
            output = planned.output
            if self._mode is InvestigationMode.A0:
                break
            started = runner._perf_counter()
            default = context.default_candidate if self._mode.uses_candidate else None
            validation = validate(
                output.hypotheses,
                self._findings,
                candidate=default.service if default else None,
                context_services=context.known_services,
            )
            self._record(
                StepKind.VALIDATE,
                StepOutcome.OK if validation.verdict_completed else StepOutcome.INVALID,
                self._elapsed(started),
                output=_validation_output(validation),
                error=validation.reason,
            )
            if validation.verdict_completed or self._rounds >= max_rounds:
                break
            # 검증 불통과 + 라운드 남음: 계획 도구 실행 후 검증 피드백과 함께 재계획
            self._run_calls(context, [call for call in output.plan if call.key not in self._executed])
            feedback = _feedback(validation)

        assert output is not None
        decision = self._a0_decision(output) if validation is None else self._safe_decision(validation)
        self._record(StepKind.DECIDE, StepOutcome.OK, 0.0, output=decision.to_dict(), error=decision.reason)
        return decision

    def _first_plan(self, context: InvestigationContext) -> list[ToolCall]:
        allowed = self._runner._executor.allowed
        strategy = next((hint for hint in self._hints if hint.kind == STRATEGY), None)
        planned = strategy_plan(context, strategy.tool_order, allowed) if strategy else []
        return planned or initial_plan(context, allowed)

    def failed(self, reason: str) -> InvestigationDecision:
        safe = self._mode.safeguarded
        return InvestigationDecision(
            status=InvestigationStatus.FAILED,
            root_cause=None,
            confidence=None,
            reason=reason,
            lookup_failures=tuple(self._lookup_failures()) if safe else (),
            missing_evidence=self._missing_evidence() if safe else (),
            **self._metrics(),
        )

    def _a0_decision(self, output: PlannerOutput) -> InvestigationDecision:
        top = max(output.hypotheses, key=lambda hypothesis: hypothesis.confidence)
        return InvestigationDecision(
            status=InvestigationStatus.COMPLETED,
            root_cause=RootCause(top.service, top.mechanism),
            confidence=top.confidence,
            reason=None,
            cited_evidence_ids=top.evidence_ids,
            **self._metrics(),
        )

    def _safe_decision(self, validation: Validation) -> InvestigationDecision:
        unverified = [
            UnverifiedHypothesis(check.hypothesis.service, check.hypothesis.mechanism, check.reason or "")
            for check in validation.unverified
        ]
        if validation.reason in (CONFLICT, CANDIDATE_CONFLICT):
            unverified += [
                UnverifiedHypothesis(check.hypothesis.service, check.hypothesis.mechanism, validation.reason)
                for check in validation.checks
                if check.verified
            ]
        chosen = validation.chosen if validation.verdict_completed else None
        return InvestigationDecision(
            status=InvestigationStatus.COMPLETED if chosen else InvestigationStatus.DEFERRED,
            root_cause=RootCause(chosen.hypothesis.service, chosen.hypothesis.mechanism) if chosen else None,
            confidence=chosen.hypothesis.confidence if chosen else None,
            reason=validation.reason,
            cited_evidence_ids=chosen.valid_ids if chosen else (),
            lookup_failures=tuple(self._lookup_failures()),
            missing_evidence=self._missing_evidence(),
            unverified_hypotheses=tuple(unverified),
            **self._metrics(),
        )

    def _lookup_failures(self) -> list[LookupFailure]:
        return [
            LookupFailure(e.call.tool, e.call.args, e.outcome.value, e.error or "")
            for e in self._executions
            if e.outcome.is_lookup_failure
        ]

    def _missing_evidence(self) -> tuple[str, ...]:
        """조사 계획이 찾았으나 확보하지 못한 근거: 데이터 부재(NOT_FOUND)와 조회 실패."""
        return tuple(
            f"{e.call.key}: {e.error or e.outcome.value}"
            for e in self._executions
            if e.outcome is StepOutcome.NOT_FOUND or e.outcome.is_lookup_failure
        )

    def _metrics(self) -> dict[str, Any]:
        return {
            "injected_faults": self._faults.injected,
            "iterations": self._rounds,
            "llm_calls": self._llm_calls,
            "llm_tokens": self._llm_tokens,
            "tool_calls": len(self._executions),
            "duration_ms": self._elapsed(self._started),
            "model": self._runner._planner.model_name,
            "knowledge_items": tuple(hint.to_record() for hint in self._hints),
        }

    def _elapsed(self, started: float) -> float:
        return max(0.0, (self._runner._perf_counter() - started) * 1000)


def _validation_output(validation: Validation) -> dict[str, Any]:
    candidate = validation.candidate
    return {
        "completed": validation.verdict_completed,
        "reason": validation.reason,
        "chosen": validation.chosen.hypothesis.to_dict() if validation.chosen else None,
        "candidate": (
            {
                "service": candidate.service,
                "strong_ids": list(candidate.strong_ids),
                "attribution_ids": list(candidate.attribution_ids),
                "backed": candidate.backed,
            }
            if candidate
            else None
        ),
        "checks": [
            {
                "service": check.hypothesis.service,
                "valid_ids": list(check.valid_ids),
                "unknown_ids": list(check.unknown_ids),
                "supporting_ids": list(check.supporting_ids),
                "strong_ids": list(check.strong_ids),
                "attribution_ids": list(check.attribution_ids),
                "reason": check.reason,
            }
            for check in validation.checks
        ],
    }


def _feedback(validation: Validation) -> list[str]:
    messages = []
    for check in validation.checks:
        service = check.hypothesis.service
        if check.reason == UNKNOWN_SERVICE:
            messages.append(
                f"hypothesis {service}: unknown service; use a service name that appears in context or evidence"
            )
        elif check.unknown_ids:
            messages.append(
                f"hypothesis {service}: evidence_ids {list(check.unknown_ids)} do not exist; "
                "cite only evidence_id values listed in evidence"
            )
        elif check.reason == DOWNSTREAM:
            messages.append(
                f"hypothesis {service}: trace evidence {list(check.attribution_ids)} attributes the deepest "
                f"error to another service on the same path; {service} is a victim of that downstream failure"
            )
        elif check.reason:
            messages.append(f"hypothesis {service}: {check.reason}")
    candidate = validation.candidate
    if validation.reason == CANDIDATE_CONFLICT and candidate is not None:
        messages.append(
            f"rule_based_candidate {candidate.service} has strong evidence {list(candidate.strong_ids)} but your "
            "top hypothesis names a different service; keep the candidate unless evidence shows it is a victim"
        )
    elif validation.reason == CONFLICT:
        messages.append(
            "verified hypotheses for different services conflict; gather evidence to tell them apart"
        )
    elif validation.reason == NO_HYPOTHESIS:
        messages.append("no hypothesis given; state at least one hypothesis")
    return messages


class RecoverInvestigations:
    """lease 만료 RUNNING → PENDING (강제 종료된 작업 복구). 재실행은 RunInvestigation.execute."""

    def __init__(
        self, repository: InvestigationRepository, clock: Callable[[], datetime] = lambda: datetime.now(UTC)
    ) -> None:
        self._repository = repository
        self._clock = clock

    def execute(self) -> list[UUID]:
        return self._repository.release_expired(self._clock())
