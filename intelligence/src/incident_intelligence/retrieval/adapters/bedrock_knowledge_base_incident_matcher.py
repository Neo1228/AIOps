"""과거 Incident 검색 — AWS Bedrock Knowledge Base Retrieve.

PostgreSQL 전문 검색(A4)의 한계를 넘기 위한 선택 백엔드. 지식 베이스 문서 메타데이터에
`incident_id`, `method`, `fingerprint`, `run_id`, `status`, `detected_at`, `resolved_at`,
`repeat_of`가 있어야 Incident로 복원한다.

인덱싱은 이 어댑터가 하지 않는다. S3 데이터 소스 동기화는 AWS Knowledge Base 관리 작업이며,
`index` 호출은 명시적으로 무시한다. 상세: ADR-0044.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from incident_intelligence.correlation.application.ports import TextMatch
from incident_intelligence.correlation.domain.fingerprint import FingerprintMethod
from incident_intelligence.correlation.domain.incident import Incident, IncidentStatus

DEFAULT_NUMBER_OF_RESULTS = 50


class BedrockKnowledgeBaseIncidentMatcher:
    """Bedrock Agent Runtime Retrieve 응답을 Incident 검색 결과로 매핑."""

    def __init__(
        self,
        knowledge_base_id: str,
        region_name: str,
        client: Any | None = None,
    ) -> None:
        if not knowledge_base_id:
            raise ValueError("knowledge_base_id is required")
        self._knowledge_base_id = knowledge_base_id
        self._client = client or _client(region_name)

    def index(self, incident: Incident, document: str) -> None:
        """KB 인덱싱은 S3 데이터 소스 동기화가 담당한다. 이 경로에서는 미지원."""
        return None

    def find_most_similar(self, method: FingerprintMethod, document: str) -> TextMatch | None:
        matches = self.find_similar(method, document, limit=1)
        return matches[0] if matches else None

    def find_similar(
        self,
        method: FingerprintMethod,
        document: str,
        limit: int = 10,
        before: datetime | None = None,
        exclude_run: str | None = None,
    ) -> list[TextMatch]:
        if not document.strip():
            return []
        response = self._client.retrieve(
            knowledgeBaseId=self._knowledge_base_id,
            retrievalQuery={"text": document},
            retrievalConfiguration={
                "vectorSearchConfiguration": {"numberOfResults": max(limit * 5, DEFAULT_NUMBER_OF_RESULTS)}
            },
        )
        best: dict[object, TextMatch] = {}
        for result in response.get("retrievalResults", []):
            match = _to_match(result, method, before, exclude_run)
            if match is None:
                continue
            existing = best.get(match.incident.incident_id)
            if existing is None or match.score > existing.score:
                best[match.incident.incident_id] = match
        return sorted(best.values(), key=lambda match: match.score, reverse=True)[:limit]


def _to_match(
    result: dict[str, Any],
    method: FingerprintMethod,
    before: datetime | None,
    exclude_run: str | None,
) -> TextMatch | None:
    metadata = result.get("metadata") or {}
    if metadata.get("method") != method.value and metadata.get("synthetic_method") != method.value:
        return None
    if metadata.get("status") != IncidentStatus.RESOLVED.value:
        return None
    if exclude_run is not None and metadata.get("run_id") == exclude_run:
        return None
    try:
        detected_at = _datetime(metadata["detected_at"])
        resolved_at = _datetime(metadata["resolved_at"])
        repeat_of = metadata.get("repeat_of")
        incident = Incident(
            incident_id=UUID(str(metadata["incident_id"])),
            method=FingerprintMethod(metadata.get("method", method.value)),
            fingerprint=metadata["fingerprint"],
            run_id=metadata["run_id"],
            status=IncidentStatus.RESOLVED,
            detected_at=detected_at,
            resolved_at=resolved_at,
            repeat_of=UUID(str(repeat_of)) if repeat_of else None,
        )
        score = float(result.get("score", 0.0))
    except (KeyError, TypeError, ValueError):
        return None
    if before is not None and resolved_at >= before:
        return None
    return TextMatch(incident, score)


def _datetime(value: object) -> datetime:
    if not isinstance(value, str):
        raise ValueError("timestamp must be a string")
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _client(region_name: str) -> Any:
    import boto3  # 지연 import: PostgreSQL 경로의 의존성 부담 제거

    return boto3.client("bedrock-agent-runtime", region_name=region_name)
