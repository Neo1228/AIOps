"""온톨로지 ↔ 저장소 실제 데이터(compose·초기화 스크립트·문서·감지 신호·runbook) 정합 (ADR-0078, EXP-0104)."""

from dataclasses import replace

import pytest

from incident_intelligence.monitoring.domain.detection import FAMILIES, Signal
from incident_intelligence.ontology.adapters.repository_files import REPOSITORY_ROOT, read_repository_facts
from incident_intelligence.ontology.application.check_consistency import consistency_findings
from incident_intelligence.ontology.domain.standard import standard_ontology
from incident_intelligence.remediation.adapters.runbook_catalog import load_catalog, runbook_claims

RUNBOOKS = sorted((REPOSITORY_ROOT / "intelligence" / "runbooks").glob("*.toml"))


@pytest.fixture(scope="module")
def facts():
    return read_repository_facts()


@pytest.fixture(scope="module")
def claims():
    return tuple(claim for path in RUNBOOKS for claim in runbook_claims(load_catalog(path)))


def findings_with(facts, claims, **changes) -> str:
    return "\n".join(consistency_findings(standard_ontology(), replace(facts, **changes), claims))


def test_ontology_is_consistent_with_repository_files(facts, claims):
    assert len(RUNBOOKS) >= 2 and len(claims) >= 5
    assert consistency_findings(standard_ontology(), facts, claims) == ()


def test_facts_are_read_from_real_files(facts):
    assert facts.compose_ports["usage-service"] == 8083
    assert ("agent-orchestrator", "usage-service") in facts.compose_calls
    assert facts.compose_databases["usage-service"] == "usage"
    assert facts.documented_ports["llm-provider"] == 8090
    assert facts.queues == {"model-usage-events", "model-usage-events-dlq"}
    assert "/aiops/target/usage-service/db-max-pool-size" in facts.parameters
    assert facts.detection_families == {signal.value: family.value for signal, family in FAMILIES.items()}


def test_report_when_compose_port_differs(facts, claims):
    ports = {**facts.compose_ports, "usage-service": 9999}
    assert "service:usage-service: 온톨로지 포트 8083 ≠ compose 9999" in findings_with(
        facts, claims, compose_ports=ports
    )


def test_report_when_documented_port_is_missing(facts, claims):
    ports = {name: port for name, port in facts.documented_ports.items() if name != "tool-runtime"}
    assert "온톨로지 포트 8084 ≠ 문서 None" in findings_with(facts, claims, documented_ports=ports)


def test_report_when_compose_call_is_missing_or_extra(facts, claims):
    missing = frozenset(facts.compose_calls - {("llm-gateway", "llm-provider")})
    assert "depends_on llm-gateway → llm-provider: compose에 호출 설정 없음" in findings_with(
        facts, claims, compose_calls=missing
    )
    extra = frozenset(facts.compose_calls | {("usage-service", "llm-gateway")})
    assert "compose 호출 usage-service → llm-gateway: 온톨로지에 depends_on 없음" in findings_with(
        facts, claims, compose_calls=extra
    )


def test_report_when_database_differs(facts, claims):
    databases = {**facts.compose_databases, "usage-service": "billing"}
    message = findings_with(facts, claims, compose_databases=databases)
    assert "compose DB billing에 대응하는 Datastore 의존 없음" in message
    assert "Datastore database=usage: compose 서비스가 쓰지 않음" in message


def test_report_when_queue_or_parameter_exists_on_one_side_only(facts, claims):
    assert "큐 audit-events: 초기화 스크립트만 존재" in findings_with(
        facts, claims, queues=facts.queues | {"audit-events"}
    )
    assert "파라미터 /aiops/target/usage-service/new-key: 초기화 스크립트만 존재" in findings_with(
        facts, claims, parameters=facts.parameters | {"/aiops/target/usage-service/new-key"}
    )
    dropped = facts.parameters - {"/aiops/target/usage-service/reservation-ttl"}
    assert "reservation-ttl: 온톨로지만 존재" in findings_with(facts, claims, parameters=dropped)


def test_report_when_detection_signal_or_family_differs(facts, claims):
    families = {**facts.detection_families, "NEW_SIGNAL": "ERRORS", Signal.TIMEOUT.value: "ERRORS"}
    message = findings_with(facts, claims, detection_families=families)
    assert "감지 신호 NEW_SIGNAL: 코드만 존재" in message
    assert "감지 신호 TIMEOUT: 온톨로지 계열" in message


def test_report_when_evidence_signal_kind_is_added_in_code(facts, claims):
    assert "증거 신호 DISK_FULL: 코드만 존재" in findings_with(
        facts, claims, evidence_signals=facts.evidence_signals | {"DISK_FULL"}
    )
