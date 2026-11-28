"""오류 Event 지문 (PROJECT.md §6.2 A1·A2). 규칙 기반 정규화, LLM 미사용 (AGENTS.md R5).

| 방식 | 지문 구성 |
| --- | --- |
| a1 | 오류 코드 + 원본 메시지 (정확 일치) |
| a2 | 오류 코드 + 가변값(UUID, ISO 시각, 16진 ID, 숫자) 치환 메시지 |
| a2-location | a2 + 서비스 + 로거 + 예외 클래스 (코드 위치) |
| a4 | a2 (실행 안 Incident 묶기 단위). 과거 Incident 연결은 지문 대신 Incident 문서 전문 검색 (`incident_document`) |
| a7 | a2 + 원인 후보(서비스·연산·오류 유형, `evidence` 수집 결과). 후보 없으면 `root_cause=none` (판단 보류) |
"""

import re
from enum import StrEnum

from incident_intelligence.evidence.domain.evidence import RootCauseCandidate
from incident_intelligence.ingestion.domain.event import Event

SEPARATOR = " | "
NO_ROOT_CAUSE = "none"


class FingerprintMethod(StrEnum):
    A1 = "a1"
    A2 = "a2"
    A2_LOCATION = "a2-location"
    A4 = "a4"
    A7 = "a7"

    @property
    def uses_evidence(self) -> bool:
        """원인 후보 근거 필요 방식 (Phase 2)."""
        return self is FingerprintMethod.A7

    @property
    def uses_text_retrieval(self) -> bool:
        """과거 Incident 연결을 Incident 문서 전문 검색으로 판정 (A4, PROJECT.md §6.2)."""
        return self is FingerprintMethod.A4


# 치환 순서 중요: UUID → 시각 → 16진 ID → 숫자 (앞 규칙의 일부 숫자를 뒤 규칙이 덮어쓰지 않도록)
NORMALIZATION_RULES: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"),
        "<uuid>",
    ),
    (
        re.compile(r"\b\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2}(?:[.,]\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?"),
        "<time>",
    ),
    # 숫자·문자가 섞인 8자 이상 16진 문자열 (trace_id, span_id, 해시)
    (re.compile(r"\b(?=[0-9a-fA-F]*\d)(?=[0-9a-fA-F]*[a-fA-F])[0-9a-fA-F]{8,}\b"), "<hex>"),
    # 영문자·밑줄 뒤에 붙지 않은 숫자 (식별자 일부 `http2`, `v1` 보존). 소수는 정수부·소수부 각각 치환
    (re.compile(r"(?<![A-Za-z_])\d+"), "<num>"),
)


def normalize_message(message: str) -> str:
    normalized = message
    for pattern, replacement in NORMALIZATION_RULES:
        normalized = pattern.sub(replacement, normalized)
    return normalized


def fingerprint(event: Event, method: FingerprintMethod, candidate: RootCauseCandidate | None = None) -> str:
    """candidate = a7 원인 후보 (그 밖 방식은 무시)."""
    code = event.error_code or ""
    match method:
        case FingerprintMethod.A1:
            return f"{code}{SEPARATOR}{event.message}"
        case FingerprintMethod.A2 | FingerprintMethod.A4:
            return f"{code}{SEPARATOR}{normalize_message(event.message)}"
        case FingerprintMethod.A2_LOCATION:
            return SEPARATOR.join(
                (
                    code,
                    normalize_message(event.message),
                    f"service={event.service}",
                    f"logger={event.logger or ''}",
                    f"exception={event.exception_class or ''}",
                )
            )
        case FingerprintMethod.A7:
            root_cause = candidate.key if candidate is not None else NO_ROOT_CAUSE
            return f"{fingerprint(event, FingerprintMethod.A2)}{SEPARATOR}root_cause={root_cause}"
