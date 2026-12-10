"""원인 근거 강도 (USE 방법: 포화 → 오류 → 지연): 온톨로지의 신호 계열·오류 유형에서 도출.

기존 `fault_correlation.evidence_class`의 하드코딩 표(`SATURATION_SIGNALS`, `LATENCY_ERROR_TYPE`)를 대체. 규칙은 그대로:

| 근거 | 등급 |
| --- | --- |
| 가장 높은 등급 계열(포화)의 신호로 감지된 알림 | 최고 등급 (2) |
| 그 밖: 원인 후보 오류 유형의 등급 (`latency` 0, `timeout`·`saturation` 1) | 목록 값 |
| 목록에 없는 오류 유형 (예: `http_500`) | fallback 유형의 등급 (1) |
"""

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType

from incident_intelligence.ontology.domain.model import InvalidOntology, Ontology


@dataclass(frozen=True)
class EvidenceRanking:
    top: int
    saturation_signals: frozenset[str]
    error_kind_classes: Mapping[str, int]
    fallback_class: int

    def __post_init__(self) -> None:
        object.__setattr__(self, "error_kind_classes", MappingProxyType(dict(self.error_kind_classes)))

    def classify(self, signal: str, error_type: str) -> int:
        """알림(감지 신호, 원인 후보 오류 유형)의 근거 등급. 원인 후보 없음(−1)은 호출 측 판단."""
        if signal in self.saturation_signals:
            return self.top
        return self.error_kind_classes.get(error_type, self.fallback_class)


def evidence_ranking(ontology: Ontology) -> EvidenceRanking:
    families = ontology.individuals_of("SignalFamily")
    top = max(int(ontology.attribute(family.id, "evidence_class") or 0) for family in families)
    saturation = frozenset(
        signal.name
        for signal in ontology.individuals_of("DetectionSignal")
        if int(ontology.attribute(ontology.related(signal.id, "in_family")[0], "evidence_class") or 0) == top
    )
    kinds = ontology.individuals_of("ErrorKind")
    fallbacks = [kind for kind in kinds if ontology.attribute(kind.id, "fallback")]
    if len(fallbacks) != 1:
        raise InvalidOntology([f"fallback 오류 유형은 정확히 1개 (실제 {len(fallbacks)}개)"])
    listed = dict(
        sorted(
            (kind.name, int(ontology.attribute(kind.id, "evidence_class") or 0))
            for kind in kinds
            if kind not in fallbacks
        )
    )
    return EvidenceRanking(
        top=top,
        saturation_signals=saturation,
        error_kind_classes=listed,
        fallback_class=int(ontology.attribute(fallbacks[0].id, "evidence_class") or 0),
    )
