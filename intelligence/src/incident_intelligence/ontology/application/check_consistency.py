"""온톨로지 ↔ 저장소 실제 데이터 정합 검사 (ADR-0078, EXP-0104). 위반 목록 반환, 정합하면 빈 튜플.

| # | 대조 | 온톨로지 | 저장소 |
| --- | --- | --- | --- |
| 1 | 서비스 포트·존재 | Service.port | compose 포트, 문서 포트 표 |
| 2 | 서비스 간 호출 | depends_on (서비스 → 서비스) | compose `*_BASE_URL` (양방향 일치) |
| 3 | 서비스 DB | Datastore.database ← depends_on | compose `SPRING_DATASOURCE_URL` |
| 4 | 큐 | Queue.queue_name | 초기화 스크립트 큐 |
| 5 | 설정 파라미터 | Parameter | 초기화 스크립트 SSM 파라미터 (양방향 일치) |
| 6 | 감지 신호·계열 | DetectionSignal.in_family | `monitoring.domain.detection.FAMILIES` |
| 7 | 증거 신호 | EvidenceSignal | `evidence.domain.metric.SignalKind` |
| 8 | runbook | check_runbook | `intelligence/runbooks/*.toml` |
"""

from collections.abc import Iterable

from incident_intelligence.ontology.domain.model import Ontology
from incident_intelligence.ontology.domain.repository_facts import RepositoryFacts
from incident_intelligence.ontology.domain.runbook_consistency import RunbookClaim, check_runbooks
from incident_intelligence.ontology.domain.structure import structural_findings
from incident_intelligence.ontology.domain.topology import service_id

PARAMETER_PREFIX = "parameter:"


def consistency_findings(
    ontology: Ontology, facts: RepositoryFacts, runbooks: Iterable[RunbookClaim]
) -> tuple[str, ...]:
    findings = list(structural_findings(ontology))
    services = {item.name: item for item in ontology.individuals_of("Service")}
    for name, service in services.items():
        port = ontology.attribute(service.id, "port")
        if facts.compose_ports.get(name) != port:
            findings.append(f"{service.id}: 온톨로지 포트 {port} ≠ compose {facts.compose_ports.get(name)}")
        if facts.documented_ports.get(name) != port:
            findings.append(f"{service.id}: 온톨로지 포트 {port} ≠ 문서 {facts.documented_ports.get(name)}")
    expected_calls = {
        (service.name, target.split(":", 1)[1])
        for service in services.values()
        for target in ontology.related(service.id, "depends_on")
        if target.split(":", 1)[1] in services and target.startswith("service:")
    }
    actual_calls = {(a, b) for a, b in facts.compose_calls if a in services and b in services}
    for caller, callee in sorted(expected_calls - actual_calls):
        findings.append(f"depends_on {caller} → {callee}: compose에 호출 설정 없음")
    for caller, callee in sorted(actual_calls - expected_calls):
        findings.append(f"compose 호출 {caller} → {callee}: 온톨로지에 depends_on 없음")
    databases = {
        item.id: ontology.attribute(item.id, "database") for item in ontology.individuals_of("Datastore")
    }
    for name, database in sorted(facts.compose_databases.items()):
        if name not in services:
            continue
        stores = [store for store in ontology.related(service_id(name), "depends_on") if store in databases]
        if not any(databases[store] == database for store in stores):
            findings.append(f"{service_id(name)}: compose DB {database}에 대응하는 Datastore 의존 없음")
    known_databases = {value for value in databases.values() if value}
    used_databases = {database for name, database in facts.compose_databases.items() if name in services}
    for database in sorted(known_databases - used_databases):
        findings.append(f"Datastore database={database}: compose 서비스가 쓰지 않음")
    queues = {ontology.attribute(item.id, "queue_name") for item in ontology.individuals_of("Queue")}
    for queue in sorted(queues ^ set(facts.queues)):
        side = "온톨로지만" if queue in queues else "초기화 스크립트만"
        findings.append(f"큐 {queue}: {side} 존재")
    parameters = {item.name for item in ontology.individuals_of("Parameter")}
    for path in sorted(parameters ^ set(facts.parameters)):
        side = "온톨로지만" if path in parameters else "초기화 스크립트만"
        findings.append(f"파라미터 {path}: {side} 존재")
    detection = {
        item.name: ontology.related(item.id, "in_family")
        for item in ontology.individuals_of("DetectionSignal")
    }
    for name in sorted(detection.keys() ^ facts.detection_families.keys()):
        side = "온톨로지만" if name in detection else "코드만"
        findings.append(f"감지 신호 {name}: {side} 존재")
    for name, families in sorted(detection.items()):
        family = facts.detection_families.get(name)
        if family is not None and families != (f"signal-family:{family}",):
            findings.append(f"감지 신호 {name}: 온톨로지 계열 {families} ≠ 코드 {family}")
    evidence = {item.name for item in ontology.individuals_of("EvidenceSignal")}
    for name in sorted(evidence ^ set(facts.evidence_signals)):
        side = "온톨로지만" if name in evidence else "코드만"
        findings.append(f"증거 신호 {name}: {side} 존재")
    findings.extend(check_runbooks(ontology, runbooks))
    return tuple(findings)
