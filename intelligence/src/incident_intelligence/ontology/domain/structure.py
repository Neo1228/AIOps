"""온톨로지 자체 구조 규칙 (스키마 불변식 위에 얹는 의미 규칙). 위반 목록 반환, 정합하면 빈 튜플.

| # | 규칙 |
| --- | --- |
| 1 | 시간 한도(CallBudget)가 제한하는 대상은 그 한도를 쓰는 서비스의 의존 대상 |
| 2 | 파라미터 경로 `/aiops/target/<서비스>/<키>`의 서비스가 정하는 자원을 쓰고, 설정 저장소에 의존 |
| 3 | 모든 고장 양상에 드러나는 신호 1개 이상 |
| 4 | 진입 서비스 1개 이상, 모든 서비스가 진입 서비스에서 도달 가능 |
| 5 | 근거 강도 계산 가능 (fallback 오류 유형 정확히 1개) |
"""

from incident_intelligence.ontology.domain.evidence_ranking import evidence_ranking
from incident_intelligence.ontology.domain.model import InvalidOntology, Ontology
from incident_intelligence.ontology.domain.topology import entry_services, service_id

PARAMETER_PREFIX = "/aiops/target/"


def structural_findings(ontology: Ontology) -> tuple[str, ...]:
    findings: list[str] = []
    for budget in ontology.individuals_of("CallBudget"):
        owners = ontology.related(budget.id, "used_by")
        for owner in owners:
            for target in ontology.related(budget.id, "mediates"):
                if target not in ontology.related(owner, "depends_on"):
                    findings.append(f"{budget.id}: 제한 대상 {target}가 {owner}의 의존 대상 아님")
        if not owners:
            findings.append(f"{budget.id}: 사용하는 서비스 없음")
    config_stores = {item.id for item in ontology.individuals_of("ConfigStore")}
    for parameter in ontology.individuals_of("Parameter"):
        path = parameter.name
        if not path.startswith(PARAMETER_PREFIX) or path.count("/") != 4:
            findings.append(f"{parameter.id}: 경로 `{PARAMETER_PREFIX}<서비스>/<키>` 형식 아님")
            continue
        owner = service_id(path.removeprefix(PARAMETER_PREFIX).split("/", 1)[0])
        if ontology.find_individual(owner) is None:
            findings.append(f"{parameter.id}: 경로의 서비스 {owner} 없음")
            continue
        for resource in ontology.related(parameter.id, "configures"):
            if owner not in ontology.related(resource, "used_by"):
                findings.append(f"{parameter.id}: 정하는 자원 {resource}를 {owner}가 쓰지 않음")
        if not config_stores & set(ontology.related(owner, "depends_on")):
            findings.append(f"{parameter.id}: {owner}가 설정 저장소에 의존하지 않음")
    for mode in ontology.individuals_of("FailureMode"):
        if not ontology.related(mode.id, "manifests_as"):
            findings.append(f"{mode.id}: 드러나는 신호 없음")
    entries = entry_services(ontology)
    if not entries:
        findings.append("진입 서비스 없음")
    for service in ontology.individuals_of("Service"):
        if service.name not in entries and not any(
            service.id in ontology.closure(service_id(entry), "depends_on", "Service") for entry in entries
        ):
            findings.append(f"{service.id}: 진입 서비스에서 도달 불가")
    try:
        evidence_ranking(ontology)
    except InvalidOntology as error:
        findings.extend(error.problems)
    return tuple(findings)
