"""근거 등급: 온톨로지 도출 값이 기존 하드코딩 규칙과 모든 입력 조합에서 같음 (ADR-0078, 비회귀)."""

from datetime import UTC, datetime
from itertools import product

import pytest

from incident_intelligence.monitoring.domain.detection import FAMILIES, Signal, SignalFamily
from incident_intelligence.monitoring.domain.fault_correlation import (
    EVIDENCE_RANKING,
    AlertRef,
    evidence_class,
    parse_root_cause,
)
from incident_intelligence.ontology.domain.evidence_ranking import evidence_ranking
from incident_intelligence.ontology.domain.model import InvalidOntology, Ontology

T0 = datetime(2026, 12, 11, tzinfo=UTC)
ERROR_TYPES = ["latency", "timeout", "saturation", "http_500", "http_408", "http_503", "other", "Latency", ""]


def reference_evidence_class(signal: str, root_cause: str | None) -> int:
    """온톨로지 도입 전 `fault_correlation.evidence_class` 사본 (a9e23dc): 비교 기준."""
    parsed = parse_root_cause(root_cause)
    if parsed is None:
        return -1
    if signal in {"POOL_PENDING", "POOL_TIMEOUT"}:
        return 2
    return 0 if parsed[2] == "latency" else 1


def alert(signal: str, root_cause: str | None) -> AlertRef:
    return AlertRef(f"{signal}@1", signal, "usage-service", T0, 1.0, root_cause)


@pytest.mark.parametrize(
    ("signal", "error_type"),
    list(product([item.value for item in Signal], ERROR_TYPES)),
)
def test_evidence_class_matches_reference_when_any_signal_and_error_type(signal, error_type):
    root_cause = f"usage-service POST /v1/quota-reservations {error_type}".rstrip()
    assert evidence_class(alert(signal, root_cause)) == reference_evidence_class(signal, root_cause)


@pytest.mark.parametrize("signal", [item.value for item in Signal])
def test_evidence_class_is_minus_one_when_root_cause_is_missing_or_unparsable(signal):
    for root_cause in (None, "", "usage-service", "usage-service latency"):
        assert evidence_class(alert(signal, root_cause)) == reference_evidence_class(signal, root_cause) == -1


def test_saturation_signals_equal_detection_family_members():
    expected = {signal.value for signal, family in FAMILIES.items() if family is SignalFamily.SATURATION}
    assert EVIDENCE_RANKING.saturation_signals == expected == {"POOL_PENDING", "POOL_TIMEOUT"}
    assert EVIDENCE_RANKING.top == 2


def test_ranking_rejects_ontology_without_exactly_one_fallback_error_kind():
    documents = [
        {
            "class": [{"name": "SignalFamily"}, {"name": "ErrorKind"}, {"name": "Signal", "abstract": True}]
            + [{"name": "DetectionSignal", "parent": "Signal"}],
            "relation": [
                {"name": "in_family", "domain": ["Signal"], "range": ["SignalFamily"], "inverse": "members"}
            ],
            "attribute": [
                {"name": "evidence_class", "domain": ["SignalFamily", "ErrorKind"], "type": "int"},
                {"name": "fallback", "domain": ["ErrorKind"], "type": "bool"},
            ],
            "individual": [
                {"id": "signal-family:A", "class": "SignalFamily", "evidence_class": 1},
                {"id": "error-kind:x", "class": "ErrorKind", "evidence_class": 1},
            ],
        }
    ]
    with pytest.raises(InvalidOntology, match="정확히 1개"):
        evidence_ranking(Ontology.from_documents(documents))
