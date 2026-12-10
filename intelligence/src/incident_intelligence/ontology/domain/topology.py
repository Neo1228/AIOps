"""서비스 의존 그래프 질의: 호출 경로와 상·하위 서비스 (`depends_on` 순회, 서비스 클래스 한정)."""

from incident_intelligence.ontology.domain.model import Ontology

SERVICE = "Service"
ENTRY_SERVICE = "EntryService"


def service_id(name: str) -> str:
    return f"service:{name}"


def _names(ids: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(ident.split(":", 1)[1] for ident in ids)


def has_service(ontology: Ontology, name: str) -> bool:
    return ontology.is_a(service_id(name), SERVICE)


def downstream_services(ontology: Ontology, name: str) -> tuple[str, ...]:
    """name이 직·간접 호출하는 서비스 (가까운 순). 온톨로지에 없는 서비스 = ()."""
    if not has_service(ontology, name):
        return ()
    return _names(ontology.closure(service_id(name), "depends_on", SERVICE))


def upstream_services(ontology: Ontology, name: str) -> tuple[str, ...]:
    """name을 직·간접 호출하는 서비스 (가까운 순). 온톨로지에 없는 서비스 = ()."""
    if not has_service(ontology, name):
        return ()
    return _names(ontology.closure(service_id(name), "dependency_of", SERVICE))


def entry_services(ontology: Ontology) -> tuple[str, ...]:
    return tuple(individual.name for individual in ontology.individuals_of(ENTRY_SERVICE))


def request_path(ontology: Ontology, name: str) -> tuple[str, ...]:
    """진입 서비스 → name 최단 호출 경로 (서비스 이름, 양 끝 포함). 진입 서비스가 여럿이면 가장 짧은 것, 경로 없음·온톨로지에 없는 서비스 = ()."""
    if not has_service(ontology, name):
        return ()
    paths = [
        ontology.shortest_path(service_id(entry), service_id(name), "depends_on", SERVICE)
        for entry in entry_services(ontology)
    ]
    reachable = [path for path in paths if path]
    return _names(min(reachable, key=len)) if reachable else ()
