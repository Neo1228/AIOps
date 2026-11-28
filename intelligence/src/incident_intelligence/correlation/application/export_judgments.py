"""판정 내보내기 (공유 계약 judgment-export.v1: 한 줄 = 오류 Event 1건). 평가기와의 유일한 연결점.

선택 필드(`OPTIONAL_EXPORT_FIELDS`): `root_cause_candidate`·`evidence_ref`는 근거 사용 방식(a7) 줄,
`match_score`는 전문 검색 방식(a4) 줄에만 기록. 그 밖 방식의 줄은 Phase 1과 동일.
"""

from datetime import UTC
from typing import Any

from incident_intelligence.correlation.application.ports import JudgedEvent, JudgmentRepository
from incident_intelligence.correlation.domain.fingerprint import FingerprintMethod

EXPORT_FIELDS = (
    "event_id",
    "run_id",
    "source",
    "observed_at",
    "service",
    "error_code",
    "category",
    "method",
    "fingerprint",
    "incident_id",
    "decision",
    "repeat_of",
    "processing_ms",
    "llm_tokens",
)
OPTIONAL_EXPORT_FIELDS = ("root_cause_candidate", "evidence_ref", "match_score")


def export_record(judged: JudgedEvent) -> dict[str, Any]:
    record = {
        "event_id": str(judged.event_id),
        "run_id": judged.run_id,
        "source": judged.source,
        "observed_at": judged.observed_at.astimezone(UTC).isoformat(),
        "service": judged.service,
        "error_code": judged.error_code,
        "category": judged.category.value if judged.category else None,
        "method": judged.method.value,
        "fingerprint": judged.fingerprint,
        "incident_id": str(judged.incident_id) if judged.incident_id else None,
        "decision": judged.decision.value,
        "repeat_of": str(judged.repeat_of) if judged.repeat_of else None,
        "processing_ms": round(judged.processing_ms, 3),
        "llm_tokens": judged.llm_tokens,
    }
    ordered = {name: record[name] for name in EXPORT_FIELDS}
    if judged.evidence is not None:
        candidate = judged.evidence.candidate
        ref = judged.evidence.ref
        ordered["root_cause_candidate"] = (
            {
                "service": candidate.service,
                "operation": candidate.operation,
                "error_type": candidate.error_type,
            }
            if candidate
            else None
        )
        ordered["evidence_ref"] = {
            "kind": ref.kind.value,
            "trace_id": ref.trace_id,
            "span_ids": list(ref.span_ids),
            "metric_signals": list(ref.metric_signals),
            "reason": ref.reason,
        }
    if judged.method.uses_text_retrieval:
        ordered["match_score"] = round(judged.match_score, 6) if judged.match_score is not None else None
    return ordered


def export_judgments(judgments: JudgmentRepository, method: FingerprintMethod) -> list[dict[str, Any]]:
    return [export_record(judged) for judged in judgments.list_judged_events(method)]
