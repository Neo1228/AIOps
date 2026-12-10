"""온톨로지 모델: 스키마·개체 불변식 위반 검출과 그래프 탐색 (ADR-0078)."""

import copy

import pytest

from incident_intelligence.ontology.domain.model import InvalidOntology, Ontology

SCHEMA = {
    "class": [
        {"name": "Component", "abstract": True},
        {"name": "Service", "parent": "Component", "required": ["port"]},
        {"name": "EntryService", "parent": "Service"},
        {"name": "Store", "parent": "Component"},
        {"name": "Resource", "abstract": True},
        {"name": "Pool", "parent": "Resource"},
    ],
    "relation": [
        {
            "name": "depends_on",
            "domain": ["Component"],
            "range": ["Component"],
            "inverse": "dependency_of",
        },
        {"name": "uses_resource", "domain": ["Component"], "range": ["Resource"], "inverse": "used_by"},
        {"name": "owner", "domain": ["Pool"], "range": ["Service"], "functional": True},
    ],
    "attribute": [
        {"name": "port", "domain": ["Service"], "type": "int"},
        {"name": "mode", "domain": ["Store"], "type": "str", "values": ["a", "b"]},
        {"name": "flag", "domain": ["Store"], "type": "bool"},
    ],
    "individual": [
        {
            "id": "service:edge",
            "class": "EntryService",
            "port": 80,
            "depends_on": ["service:mid", "store:db"],
        },
        {"id": "service:mid", "class": "Service", "port": 81, "depends_on": ["service:leaf"]},
        {"id": "service:leaf", "class": "Service", "port": 82, "depends_on": ["service:edge"]},
        {"id": "store:db", "class": "Store", "mode": "a", "flag": True},
        {"id": "resource:mid/pool", "class": "Pool", "owner": ["service:mid"]},
    ],
}


def build(mutate=None) -> Ontology:
    document = copy.deepcopy(SCHEMA)
    if mutate is not None:
        mutate(document)
    return Ontology.from_documents([document])


def problems_of(mutate) -> str:
    with pytest.raises(InvalidOntology) as raised:
        build(mutate)
    return str(raised.value)


def test_load_ontology_when_document_is_consistent():
    ontology = build()
    assert ontology.get_individual("service:edge").class_name == "EntryService"
    assert ontology.get_individual("service:edge").name == "edge"
    assert ontology.attribute("service:mid", "port") == 81


def test_individuals_of_includes_subclass_when_class_is_parent():
    ontology = build()
    assert [item.id for item in ontology.individuals_of("Service")] == [
        "service:edge",
        "service:leaf",
        "service:mid",
    ]
    assert [item.id for item in ontology.individuals_of("EntryService")] == ["service:edge"]
    assert ontology.is_a("service:edge", "Component")
    assert not ontology.is_a("store:db", "Service")


def test_related_resolves_inverse_name_when_relation_is_declared_forward():
    ontology = build()
    assert ontology.related("service:mid", "depends_on") == ("service:leaf",)
    assert ontology.related("service:mid", "dependency_of") == ("service:edge",)
    with pytest.raises(KeyError):
        ontology.related("service:mid", "unknown_relation")


def test_closure_terminates_when_dependencies_form_a_cycle():
    ontology = build()
    assert ontology.closure("service:edge", "depends_on") == ("service:mid", "store:db", "service:leaf")
    assert ontology.closure("service:edge", "depends_on", within="Service") == ("service:mid", "service:leaf")
    assert ontology.closure("service:edge", "dependency_of", within="Service") == (
        "service:leaf",
        "service:mid",
    )


def test_shortest_path_returns_endpoints_when_target_is_reachable():
    ontology = build()
    assert ontology.shortest_path("service:edge", "service:leaf", "depends_on") == (
        "service:edge",
        "service:mid",
        "service:leaf",
    )
    assert ontology.shortest_path("service:edge", "service:edge", "depends_on") == ("service:edge",)
    assert ontology.shortest_path("store:db", "service:leaf", "depends_on") == ()


def test_get_individual_raises_when_missing_and_find_returns_none():
    ontology = build()
    assert ontology.find_individual("service:none") is None
    with pytest.raises(KeyError):
        ontology.get_individual("service:none")


def test_reject_when_class_parent_is_missing():
    assert "부모 Ghost 없음" in problems_of(
        lambda d: d["class"].append({"name": "Orphan", "parent": "Ghost"})
    )


def test_reject_when_class_hierarchy_has_cycle():
    def mutate(document):
        document["class"][0]["parent"] = "EntryService"

    assert "계층 순환" in problems_of(mutate)


def test_reject_when_relation_range_class_is_missing():
    def mutate(document):
        document["relation"][0]["range"] = ["Ghost"]

    assert "range 클래스 Ghost 없음" in problems_of(mutate)


def test_reject_when_inverse_name_collides_with_forward_name():
    def mutate(document):
        document["relation"][0]["inverse"] = "uses_resource"

    assert "역방향 이름 uses_resource가 정방향 이름과 충돌" in problems_of(mutate)


def test_reject_when_attribute_name_collides_with_relation_name():
    assert "관계 이름과 충돌" in problems_of(
        lambda d: d["attribute"].append({"name": "used_by", "domain": ["Store"], "type": "str"})
    )


def test_reject_when_individual_id_is_duplicate():
    def mutate(document):
        document["individual"].append({"id": "store:db", "class": "Store"})

    assert "개체 store:db 중복" in problems_of(mutate)


def test_reject_when_individual_id_has_bad_format():
    assert "id 형식" in problems_of(lambda d: d["individual"].append({"id": "Bad Id", "class": "Store"}))


def test_reject_when_individual_class_is_abstract():
    assert "추상 클래스 Resource" in problems_of(
        lambda d: d["individual"].append({"id": "resource:x", "class": "Resource"})
    )


def test_reject_when_required_attribute_is_missing():
    def mutate(document):
        del document["individual"][1]["port"]

    assert "필수 `port` 없음" in problems_of(mutate)


def test_reject_when_attribute_has_wrong_type_or_value():
    def mutate(document):
        document["individual"][3]["flag"] = "yes"
        document["individual"][3]["mode"] = "c"

    message = problems_of(mutate)
    assert "속성 flag는 bool" in message
    assert "속성 mode 값 'c'" in message


def test_reject_when_integer_attribute_is_boolean():
    def mutate(document):
        document["individual"][1]["port"] = True

    assert "속성 port는 int" in problems_of(mutate)


def test_reject_when_attribute_is_used_on_wrong_class():
    def mutate(document):
        document["individual"][3]["port"] = 1

    assert "속성 port는 ['Service'] 개체 전용" in problems_of(mutate)


def test_reject_when_relation_target_is_missing_or_out_of_range():
    def mutate(document):
        document["individual"][0]["uses_resource"] = ["service:mid", "resource:ghost/pool"]

    message = problems_of(mutate)
    assert "관계 uses_resource 대상 service:mid는 ['Resource'] 아님" in message
    assert "대상 resource:ghost/pool 없음" in message


def test_reject_when_relation_is_used_outside_its_domain():
    def mutate(document):
        document["individual"][3]["owner"] = ["service:mid"]

    assert "관계 owner의 domain" in problems_of(mutate)


def test_reject_when_functional_relation_has_two_targets():
    def mutate(document):
        document["individual"][4]["owner"] = ["service:mid", "service:leaf"]

    assert "functional 관계 owner 대상 2개" in problems_of(mutate)


def test_reject_when_inverse_name_is_used_in_individual():
    def mutate(document):
        document["individual"][1]["dependency_of"] = ["service:edge"]

    assert "역방향 이름은 정방향으로만 선언" in problems_of(mutate)


def test_report_every_problem_when_document_has_several_violations():
    def mutate(document):
        document["individual"][0]["port"] = "x"
        document["individual"][1]["depends_on"] = ["service:ghost"]
        document["class"].append({"name": "Orphan", "parent": "Ghost"})

    assert len(problems_of(mutate).splitlines()) == 4  # 머리말 + 위반 3건
