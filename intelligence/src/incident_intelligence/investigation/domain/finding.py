"""도구 조회 결과의 근거 항목과 근거 ID.

근거 ID = `<종류>-<원본 위치 sha1 앞 10자리>` (예: `span-3fa9c1d2e4`). 원본 위치(ref)에서 결정 → 같은 데이터는 재시도·
복구 재실행·방식(safe·a0)과 무관하게 같은 ID. 종류 접두는 LLM 인용 오류(종류 혼동) 감소용.

근거 강도 (Evidence Validator 완료 조건):
- STRONG: trace 원인 귀속(a7 규칙), 오류 span, 지표 이상 신호 → 원인 서비스 직접 측정
- WEAK: 오류 로그(하위 장애가 상위 서비스 로그에도 남음), 후보 변경(변경 ≠ 장애)
- 증상(symptom): STRONG 종류라도 호출 측 대기 실패(클라이언트 timeout 계열 지표) → 하위 장애의 결과일 뿐, 원인 근거 아님(WEAK 취급)
"""

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

EVIDENCE_ID_HASH_LENGTH = 10


class FindingKind(StrEnum):
    LOG = "log"
    SPAN = "span"
    TRACE = "trace"
    METRIC = "metric"
    CHANGE = "change"

    @property
    def strong(self) -> bool:
        return self in (FindingKind.SPAN, FindingKind.TRACE, FindingKind.METRIC)


def evidence_id(kind: FindingKind, ref: str) -> str:
    digest = hashlib.sha1(ref.encode("utf-8"), usedforsecurity=False).hexdigest()
    return f"{kind.value}-{digest[:EVIDENCE_ID_HASH_LENGTH]}"


@dataclass(frozen=True)
class Finding:
    """근거 항목 1건. services = 근거가 가리키는 서비스, anomalous = 이상(오류·신호·변경) 여부,
    symptom = 호출 측 증상(하위 대기 실패) 여부."""

    kind: FindingKind
    ref: str
    services: frozenset[str]
    anomalous: bool
    summary: str
    symptom: bool = False

    @property
    def evidence_id(self) -> str:
        return evidence_id(self.kind, self.ref)

    @property
    def strong(self) -> bool:
        return self.kind.strong and not self.symptom

    def supports(self, service: str) -> bool:
        return self.anomalous and service in self.services

    @property
    def trace_id(self) -> str | None:
        """TRACE ref = `<trace_id>`, SPAN ref = `<trace_id>/<span_id>` (trace.span_path 도구 규약)."""
        if self.kind is FindingKind.TRACE:
            return self.ref
        if self.kind is FindingKind.SPAN:
            return self.ref.split("/", 1)[0]
        return None

    def to_dict(self) -> dict[str, Any]:
        return {
            "evidence_id": self.evidence_id,
            "kind": self.kind.value,
            "ref": self.ref,
            "services": sorted(self.services),
            "anomalous": self.anomalous,
            "summary": self.summary,
            "symptom": self.symptom,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "Finding":
        return cls(
            FindingKind(data["kind"]),
            str(data["ref"]),
            frozenset(data["services"]),
            bool(data["anomalous"]),
            str(data["summary"]),
            bool(data.get("symptom", False)),
        )


@dataclass(frozen=True)
class ToolCall:
    tool: str
    args: Mapping[str, Any] = field(default_factory=dict)

    @property
    def key(self) -> str:
        """같은 호출 판정(중복 계획 제거)."""
        return f"{self.tool} {json.dumps(dict(self.args), sort_keys=True, ensure_ascii=False)}"

    def to_dict(self) -> dict[str, Any]:
        return {"tool": self.tool, "args": dict(self.args)}
