"""표준 온톨로지 데이터: 구조 규칙, 서비스 의존 질의, 정답 격리 (ADR-0078, AGENTS.md R4)."""

import re

import pytest

from incident_intelligence.ontology.adapters.toml_ontology import DATA_DIRECTORY, read_ontology
from incident_intelligence.ontology.domain.model import InvalidOntology, Ontology
from incident_intelligence.ontology.domain.standard import DATA_FILES, standard_ontology
from incident_intelligence.ontology.domain.structure import structural_findings
from incident_intelligence.ontology.domain.topology import (
    downstream_services,
    entry_services,
    has_service,
    request_path,
    upstream_services,
)

SERVICES = {
    "chat-api",
    "agent-orchestrator",
    "llm-gateway",
    "usage-service",
    "tool-runtime",
    "evidence-capture",
    "llm-provider",
}
SCENARIO_ID = re.compile(r"\bS\d{2}\b")


def test_standard_ontology_has_no_structural_findings():
    assert structural_findings(standard_ontology()) == ()


def test_standard_ontology_lists_request_path_services():
    ontology = standard_ontology()
    assert {item.name for item in ontology.individuals_of("Service")} == SERVICES
    assert entry_services(ontology) == ("chat-api",)


def test_read_ontology_matches_packaged_ontology_when_loading_data_files():
    loaded = read_ontology([DATA_DIRECTORY / name for name in DATA_FILES])
    assert loaded.individuals.keys() == standard_ontology().individuals.keys()


def test_request_path_follows_shortest_call_chain():
    ontology = standard_ontology()
    assert request_path(ontology, "usage-service") == ("chat-api", "agent-orchestrator", "usage-service")
    assert request_path(ontology, "llm-provider") == (
        "chat-api",
        "agent-orchestrator",
        "llm-gateway",
        "llm-provider",
    )
    assert request_path(ontology, "chat-api") == ("chat-api",)


def test_upstream_and_downstream_services_when_call_graph_has_a_cycle():
    ontology = standard_ontology()
    assert upstream_services(ontology, "llm-provider")[:2] == ("llm-gateway", "agent-orchestrator")
    assert set(upstream_services(ontology, "usage-service")) == {
        "agent-orchestrator",
        "chat-api",
        "tool-runtime",
    }
    assert "chat-api" in downstream_services(
        ontology, "tool-runtime"
    )  # tool-runtime → chat-api → … → tool-runtime
    assert "tool-runtime" in downstream_services(ontology, "chat-api")


def test_has_service_rejects_non_service_names():
    ontology = standard_ontology()
    assert has_service(ontology, "usage-service")
    assert not has_service(ontology, "usage-db")
    assert not has_service(ontology, "no-such-service")


def test_failure_mode_without_remedy_is_declared_for_dependency_faults():
    ontology = standard_ontology()
    assert ontology.related("failure-mode:dependency-latency", "mitigated_by") == ()
    assert ontology.related("failure-mode:resource-saturation", "mitigated_by") == (
        "remedy:configuration-adjustment",
    )


def test_resource_signals_are_reachable_through_failure_modes():
    ontology = standard_ontology()
    pool = ontology.related("resource:usage-service/db-pool", "exhibits")
    assert pool == ("failure-mode:resource-saturation",)
    assert set(ontology.related(pool[0], "manifests_as")) >= {"signal:POOL_PENDING", "signal:POOL_TIMEOUT"}
    assert ontology.related("signal:POOL_PENDING", "manifested_by") == ("failure-mode:resource-saturation",)


@pytest.mark.parametrize("name", DATA_FILES)
def test_data_files_carry_no_scenario_ids(name):
    """R4: 온톨로지 데이터는 메커니즘 수준 개념만, 시나리오 ID(S01~S14) 금지. 정답 영역 참조는 `make lint-guardrails`가 검사."""
    assert not SCENARIO_ID.search((DATA_DIRECTORY / name).read_text(encoding="utf-8"))


def test_loading_a_broken_standard_document_raises_with_all_problems():
    with pytest.raises(InvalidOntology) as raised:
        Ontology.from_documents(
            [{"individual": [{"id": "service:x", "class": "Service"}, {"id": "service:x", "class": "Ghost"}]}]
        )
    assert raised.value.problems


def test_service_queries_return_empty_when_service_is_unknown():
    ontology = standard_ontology()
    assert request_path(ontology, "floci") == ()
    assert upstream_services(ontology, "floci") == ()
    assert downstream_services(ontology, "floci") == ()
