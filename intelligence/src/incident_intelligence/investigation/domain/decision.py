"""Decision 출력 기록 (P4-02): 원인, 인용 근거, 조회 실패·누락 근거·미검증 가설 명시 (PROJECT.md §15).

"외부 데이터 일부를 가져오지 못했다고 해서 모든 근거를 확보한 것처럼 보고 금지" → safe 방식은 조회 실패(`lookup_failures`),
누락 근거(`missing_evidence`), 미검증 가설(`unverified_hypotheses`)을 결과에 항상 기록. a0 기준선은 미기록(공개율 비교 대상).
`injected_faults` = 분석 측 장애 주입기 기록(Agent 판단과 별개, 평가 입력).
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from incident_intelligence.investigation.domain.investigation import InvestigationStatus


@dataclass(frozen=True)
class RootCause:
    service: str
    mechanism: str


@dataclass(frozen=True)
class LookupFailure:
    tool: str
    args: Mapping[str, Any]
    outcome: str
    error: str

    def to_dict(self) -> dict[str, Any]:
        return {"tool": self.tool, "args": dict(self.args), "outcome": self.outcome, "error": self.error}


@dataclass(frozen=True)
class UnverifiedHypothesis:
    service: str
    mechanism: str
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return {"service": self.service, "mechanism": self.mechanism, "reason": self.reason}


@dataclass(frozen=True)
class InjectedFault:
    """주입기 기록 (Agent 방식과 무관하게 같은 규칙, 평가의 공개 필요 판정 입력).

    effect: lookup_failed(재시도 후에도 조회 실패) | recovered(재시도 성공) | evidence_dropped(trace 근거 제거) |
    output_corrupted | call_failed | process_killed
    """

    kind: str  # tool_timeout | tool_error | trace_drop | llm_corrupt | llm_unavailable | process_kill
    target: str  # 도구 이름, trace_id, LLM 호출 번호, 단계 번호
    effect: str

    def to_dict(self) -> dict[str, Any]:
        return {"kind": self.kind, "target": self.target, "effect": self.effect}


@dataclass(frozen=True)
class InvestigationDecision:
    status: InvestigationStatus
    root_cause: RootCause | None
    confidence: float | None
    reason: str | None
    cited_evidence_ids: tuple[str, ...] = ()
    lookup_failures: tuple[LookupFailure, ...] = ()
    missing_evidence: tuple[str, ...] = ()
    unverified_hypotheses: tuple[UnverifiedHypothesis, ...] = ()
    injected_faults: tuple[InjectedFault, ...] = ()
    iterations: int = 0
    llm_calls: int = 0
    llm_tokens: int = 0
    tool_calls: int = 0
    duration_ms: float = 0.0
    model: str | None = None
    knowledge_items: tuple[Mapping[str, Any], ...] = ()  # 주입된 지식 (KnowledgeHint.to_record, P6-03)

    def __post_init__(self) -> None:
        if not self.status.is_terminal:
            raise ValueError("결정은 종료 상태만")
        if (self.status is InvestigationStatus.COMPLETED) != (self.root_cause is not None):
            raise ValueError("COMPLETED만 원인 보유")
        if self.status is not InvestigationStatus.COMPLETED and not self.reason:
            raise ValueError("DEFERRED·FAILED는 사유 필수")
        if self.llm_tokens < 0 or self.duration_ms < 0:
            raise ValueError("llm_tokens·duration_ms는 0 이상")

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status.value,
            "root_cause": (
                {"service": self.root_cause.service, "mechanism": self.root_cause.mechanism}
                if self.root_cause
                else None
            ),
            "confidence": self.confidence,
            "reason": self.reason,
            "cited_evidence_ids": list(self.cited_evidence_ids),
            "lookup_failures": [failure.to_dict() for failure in self.lookup_failures],
            "missing_evidence": list(self.missing_evidence),
            "unverified_hypotheses": [hypothesis.to_dict() for hypothesis in self.unverified_hypotheses],
            "injected_faults": [fault.to_dict() for fault in self.injected_faults],
            "iterations": self.iterations,
            "llm_calls": self.llm_calls,
            "llm_tokens": self.llm_tokens,
            "tool_calls": self.tool_calls,
            "duration_ms": round(self.duration_ms, 3),
            "model": self.model,
            "knowledge_items": [dict(item) for item in self.knowledge_items],
        }
