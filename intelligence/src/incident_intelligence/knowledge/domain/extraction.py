"""경험 추출 규칙 (P6-02, PROJECT.md §8.3 3·4단계): 저장된 Investigation 결정·단계 기록 → 지식 후보. LLM 미사용 (R5).

정답 미참조: 입력은 Investigation 결정(원인·인용 근거·미검증 가설), 단계 기록(도구 순서·결과 근거·검증 결과), Context뿐.
후보의 옳고 그름은 승인 단계(담당자 또는 검토 대역)에서 판단.

| 대상 Investigation | 제외 사유 |
| --- | --- |
| 안전장치 방식(safe·safe-nocand) COMPLETED·DEFERRED | `not_concluded`(FAILED·미종료), `unverified_mode`(a0: 근거 검증 없음), `fault_injected`(분석 측 장애 주입 결과), `knowledge_injected`(지식 주입 실행: 자기 강화 차단), `no_signature`(원인 후보 없는 Context) |

| 종류 | 생성 조건 | 내용 |
| --- | --- | --- |
| EPISODE | COMPLETED | 확정 원인, 인용 근거 종류, 인용 근거 요약(최대 3건) |
| STRATEGY | COMPLETED + 인용 근거를 낸 도구 1개 이상 | 인용 근거를 낸 도구의 실행 순서(중복 제거), 적용 조건(오류 유형·지표 신호 종류·trace 유무·후보 처리 구분) |
| REFUTATION | 미검증 가설 중 사유가 내용 기각(`downstream_attributed`·`no_supporting_evidence`·`weak_evidence_only`), 확정 원인과 다른 서비스 | 기각 가설, 사유, 반박 근거 종류(하위 귀속 = 귀속 근거, 그 밖 = 지지 근거) |

- 형식 오류 사유(`unknown_service`·`unknown_evidence_ids`)와 상충(`conflicting_hypotheses`·`candidate_conflict`)은 가설 내용의 반박이
  아님 → REFUTATION 제외
- 단계 기록은 마지막 시도만 (복구 재실행 전 시도 제외, 결정과 같은 시도)
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from incident_intelligence.investigation.domain.context import InvestigationContext
from incident_intelligence.investigation.domain.investigation import (
    Investigation,
    InvestigationStatus,
    InvestigationStep,
    StepKind,
    StepOutcome,
)
from incident_intelligence.investigation.domain.knowledge_hint import KnowledgeMode
from incident_intelligence.knowledge.domain.knowledge import IncidentSignature, KnowledgeKind

REFUTATION_REASONS = frozenset({"downstream_attributed", "no_supporting_evidence", "weak_evidence_only"})
MAX_EVIDENCE_SUMMARIES = 3
SUMMARY_LENGTH = 160

NOT_CONCLUDED = "not_concluded"
UNVERIFIED_MODE = "unverified_mode"
FAULT_INJECTED = "fault_injected"
KNOWLEDGE_INJECTED = "knowledge_injected"
NO_SIGNATURE = "no_signature"


@dataclass(frozen=True)
class KnowledgeCandidate:
    kind: KnowledgeKind
    signature: IncidentSignature
    content: Mapping[str, Any]

    @property
    def key(self) -> str:
        """(종류, 키)별 버전 관리 단위."""
        match self.kind:
            case KnowledgeKind.EPISODE:
                return f"{self.signature.key} => {self.content['root_cause']['service']}"
            case KnowledgeKind.STRATEGY:
                return f"{self.signature.key} => {' > '.join(self.content['tool_order'])}"
        hypothesis = self.content["rejected_hypothesis"]
        return f"{self.signature.key} !> {hypothesis['service']} ({self.content['reason']})"


def skip_reason(investigation: Investigation) -> str | None:
    if investigation.status not in (InvestigationStatus.COMPLETED, InvestigationStatus.DEFERRED):
        return NOT_CONCLUDED
    if not investigation.mode.safeguarded:
        return UNVERIFIED_MODE
    if investigation.fault_profile:
        return FAULT_INJECTED
    if investigation.settings.get("knowledge", KnowledgeMode.NONE.value) != KnowledgeMode.NONE.value:
        return KNOWLEDGE_INJECTED
    return None


def _kind_of(evidence_id: str) -> str:
    """근거 ID = `<종류>-<해시>` (investigation 근거 ID 규칙)."""
    return evidence_id.split("-", 1)[0]


def _kinds(evidence_ids: Sequence[str]) -> list[str]:
    return sorted({_kind_of(evidence_id) for evidence_id in evidence_ids})


def extract(
    investigation: Investigation, steps: Sequence[InvestigationStep], context: InvestigationContext
) -> list[KnowledgeCandidate]:
    """skip_reason 통과 Investigation 1건 → 후보. 서명 없으면 빈 목록."""
    signature = IncidentSignature.from_context(context)
    if signature is None:
        return []
    decision = dict(investigation.decision or {})
    current = [step for step in steps if step.attempt == investigation.attempt]
    candidates: list[KnowledgeCandidate] = []
    root = decision.get("root_cause")
    if investigation.status is InvestigationStatus.COMPLETED and root:
        cited = list(decision.get("cited_evidence_ids", []))
        candidates.append(_episode(signature, root, cited, current))
        strategy = _strategy(signature, cited, current, context)
        if strategy is not None:
            candidates.append(strategy)
    candidates += _refutations(signature, decision, current, root["service"] if root else None)
    return candidates


def _tool_findings(steps: Sequence[InvestigationStep]) -> list[tuple[str, list[Mapping[str, Any]]]]:
    return [
        (str(step.tool), list((step.output or {}).get("findings", [])))
        for step in steps
        if step.kind is StepKind.TOOL and step.outcome is StepOutcome.OK
    ]


def _episode(
    signature: IncidentSignature,
    root: Mapping[str, Any],
    cited: list[str],
    steps: Sequence[InvestigationStep],
) -> KnowledgeCandidate:
    summaries = {
        finding["evidence_id"]: str(finding.get("summary", ""))[:SUMMARY_LENGTH]
        for _, findings in _tool_findings(steps)
        for finding in findings
    }
    return KnowledgeCandidate(
        KnowledgeKind.EPISODE,
        signature,
        {
            "root_cause": {"service": str(root["service"]), "mechanism": str(root.get("mechanism", ""))},
            "cited_evidence_kinds": _kinds(cited),
            "evidence_summaries": [summaries[i] for i in cited if i in summaries][:MAX_EVIDENCE_SUMMARIES],
        },
    )


def _strategy(
    signature: IncidentSignature,
    cited: list[str],
    steps: Sequence[InvestigationStep],
    context: InvestigationContext,
) -> KnowledgeCandidate | None:
    wanted = set(cited)
    order = [
        tool
        for tool, findings in _tool_findings(steps)
        if any(finding.get("evidence_id") in wanted for finding in findings)
    ]
    if not order:
        return None
    return KnowledgeCandidate(
        KnowledgeKind.STRATEGY,
        signature,
        {
            "tool_order": list(dict.fromkeys(order)),
            "applies_when": {
                "error_type": signature.error_type,
                "metric_signal_kinds": sorted({signal.kind for signal in context.metric_signals}),
                "has_trace": bool(context.trace_ids),
                "candidate_selection": context.selection,
            },
            "cited_evidence_kinds": _kinds(cited),
        },
    )


def _refutations(
    signature: IncidentSignature,
    decision: Mapping[str, Any],
    steps: Sequence[InvestigationStep],
    confirmed_service: str | None,
) -> list[KnowledgeCandidate]:
    checks: dict[str, Mapping[str, Any]] = {}
    for step in steps:  # 마지막 검증 결과가 우선
        if step.kind is StepKind.VALIDATE and isinstance(step.output, Mapping):
            for check in step.output.get("checks", []):
                checks[str(check.get("service"))] = check
    candidates: list[KnowledgeCandidate] = []
    seen: set[tuple[str, str]] = set()
    for hypothesis in decision.get("unverified_hypotheses", []):
        service, reason = str(hypothesis["service"]), str(hypothesis["reason"])
        if reason not in REFUTATION_REASONS or service == confirmed_service or (service, reason) in seen:
            continue
        seen.add((service, reason))
        check = checks.get(service, {})
        evidence = check.get("attribution_ids" if reason == "downstream_attributed" else "supporting_ids", [])
        candidates.append(
            KnowledgeCandidate(
                KnowledgeKind.REFUTATION,
                signature,
                {
                    "rejected_hypothesis": {
                        "service": service,
                        "mechanism": str(hypothesis.get("mechanism", "")),
                    },
                    "reason": reason,
                    "evidence_kinds": _kinds(list(evidence)),
                },
            )
        )
    return candidates
