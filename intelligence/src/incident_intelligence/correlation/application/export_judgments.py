"""판정 내보내기 (Phase 1 공유 계약: 한 줄 = 오류 Event 1건). 평가기와의 유일한 연결점."""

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
    return {name: record[name] for name in EXPORT_FIELDS}


def export_judgments(judgments: JudgmentRepository, method: FingerprintMethod) -> list[dict[str, Any]]:
    return [export_record(judged) for judged in judgments.list_judged_events(method)]
