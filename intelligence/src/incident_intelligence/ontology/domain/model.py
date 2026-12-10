"""온톨로지 모델: 클래스·관계·속성·개체와 불변식 검증, 그래프 탐색 (ADR-0078). 규칙 기반, LLM 미사용 (AGENTS.md R5).

용어는 W3C RDFS·OWL 2 어휘 대응: 클래스(class, subClassOf), 관계(object property: domain, range, inverseOf, functional),
속성(data property), 개체(individual). 추론기 없음: 클래스 계층과 관계 순회(BFS)만 제공 (`docs/decisions/0078-ontology.md` 단계 검토).

| 검증 | 규칙 |
| --- | --- |
| 클래스 | 이름 유일, 부모 존재, 계층 순환 없음 |
| 관계 | 이름·역방향 이름 유일, domain·range 클래스 존재, 역방향 이름은 정방향과 충돌 없음 |
| 속성 | 이름 유일, domain 클래스 존재, 형(int·str·bool), 값 목록(values) |
| 개체 | id 형식 `<종류>:<이름>`·유일, 클래스 존재·비추상, 선언된 관계·속성만 사용, domain·range 충족, 참조 대상 존재, functional 관계 ≤ 1 |
| 필수 | 클래스 `required`(상속 포함)에 나열한 관계·속성 존재 |
"""

import re
from collections import deque
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any

ID_PATTERN = re.compile(r"^[a-z][a-z0-9-]*:[A-Za-z0-9._/-]+$")
ATTRIBUTE_TYPES = {"int": int, "str": str, "bool": bool}
RESERVED_KEYS = frozenset({"id", "class", "label", "description"})

AttributeValue = int | str | bool


class InvalidOntology(ValueError):
    """불변식 위반 전체 목록을 가진 오류."""

    def __init__(self, problems: Sequence[str]) -> None:
        self.problems = tuple(problems)
        super().__init__(f"온톨로지 불변식 위반 {len(self.problems)}건:\n- " + "\n- ".join(self.problems))


@dataclass(frozen=True)
class ConceptClass:
    name: str
    parent: str | None = None
    abstract: bool = False
    required: frozenset[str] = frozenset()
    description: str = ""


@dataclass(frozen=True)
class RelationType:
    name: str
    domain: frozenset[str]
    range: frozenset[str]
    inverse: str | None = None
    functional: bool = False
    description: str = ""


@dataclass(frozen=True)
class AttributeType:
    name: str
    domain: frozenset[str]
    kind: str
    values: frozenset[str | int] = frozenset()
    description: str = ""


@dataclass(frozen=True)
class Individual:
    id: str
    class_name: str
    label: str
    attributes: Mapping[str, AttributeValue] = field(default_factory=dict)
    relations: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    description: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "attributes", MappingProxyType(dict(self.attributes)))
        object.__setattr__(self, "relations", MappingProxyType(dict(self.relations)))

    @property
    def name(self) -> str:
        """id의 `<종류>:` 뒤 이름."""
        return self.id.split(":", 1)[1]


def _strings(raw: Any, field_name: str, where: str, problems: list[str]) -> list[str]:
    if raw is None:
        return []
    if not isinstance(raw, list) or not all(isinstance(item, str) for item in raw):
        problems.append(f"{where}: {field_name}는 문자열 목록")
        return []
    return list(raw)


def parse_documents(
    documents: Iterable[Mapping[str, Any]],
) -> tuple[list[ConceptClass], list[RelationType], list[AttributeType], list[dict[str, Any]], list[str]]:
    """TOML 문서 목록(`class`·`relation`·`attribute`·`individual` 표 배열)을 값 객체로 변환. 형식 오류는 problems."""
    problems: list[str] = []
    classes: list[ConceptClass] = []
    relations: list[RelationType] = []
    attributes: list[AttributeType] = []
    individuals: list[dict[str, Any]] = []
    for document in documents:
        for key in document:
            if key not in {"class", "relation", "attribute", "individual"}:
                problems.append(f"알 수 없는 최상위 표 `{key}`")
        for raw in document.get("class", []):
            where = f"class {raw.get('name')!r}"
            classes.append(
                ConceptClass(
                    name=str(raw.get("name", "")),
                    parent=raw.get("parent"),
                    abstract=bool(raw.get("abstract", False)),
                    required=frozenset(_strings(raw.get("required"), "required", where, problems)),
                    description=str(raw.get("description", "")),
                )
            )
        for raw in document.get("relation", []):
            where = f"relation {raw.get('name')!r}"
            relations.append(
                RelationType(
                    name=str(raw.get("name", "")),
                    domain=frozenset(_strings(raw.get("domain"), "domain", where, problems)),
                    range=frozenset(_strings(raw.get("range"), "range", where, problems)),
                    inverse=raw.get("inverse"),
                    functional=bool(raw.get("functional", False)),
                    description=str(raw.get("description", "")),
                )
            )
        for raw in document.get("attribute", []):
            where = f"attribute {raw.get('name')!r}"
            attributes.append(
                AttributeType(
                    name=str(raw.get("name", "")),
                    domain=frozenset(_strings(raw.get("domain"), "domain", where, problems)),
                    kind=str(raw.get("type", "")),
                    values=frozenset(raw.get("values", [])),
                    description=str(raw.get("description", "")),
                )
            )
        individuals.extend(document.get("individual", []))
    return classes, relations, attributes, individuals, problems


class Ontology:
    """검증된 온톨로지. 생성 시 불변식을 모두 검사해 위반이 있으면 `InvalidOntology`."""

    def __init__(
        self,
        classes: Sequence[ConceptClass],
        relation_types: Sequence[RelationType],
        attribute_types: Sequence[AttributeType],
        individuals: Sequence[Individual],
        pending_problems: Sequence[str] = (),
    ) -> None:
        problems = list(pending_problems)
        self._classes = _index(classes, "클래스", problems)
        self._relation_types = _index(relation_types, "관계", problems)
        self._attribute_types = _index(attribute_types, "속성", problems)
        self._individuals = _index(individuals, "개체", problems, key=lambda item: item.id)
        self._inverse_of = {
            relation.inverse: relation.name for relation in relation_types if relation.inverse is not None
        }
        self._check_schema(problems)
        self._check_individuals(problems)
        if problems:
            raise InvalidOntology(problems)
        self._children = self._build_children()
        self._forward = self._build_forward()
        self._backward = self._build_backward()

    @classmethod
    def from_documents(cls, documents: Iterable[Mapping[str, Any]]) -> "Ontology":
        classes, relations, attributes, raw_individuals, problems = parse_documents(documents)
        individuals = []
        relation_names = {relation.name for relation in relations}
        for raw in raw_individuals:
            relation_values: dict[str, tuple[str, ...]] = {}
            attribute_values: dict[str, AttributeValue] = {}
            ident = str(raw.get("id", ""))
            for key, value in raw.items():
                if key in RESERVED_KEYS:
                    continue
                if key in relation_names:
                    items = _strings(value, key, f"개체 {ident!r}", problems)
                    relation_values[key] = tuple(items)
                else:
                    attribute_values[key] = value
            individuals.append(
                Individual(
                    id=ident,
                    class_name=str(raw.get("class", "")),
                    label=str(raw.get("label", ident.split(":", 1)[-1])),
                    attributes=attribute_values,
                    relations=relation_values,
                    description=str(raw.get("description", "")),
                )
            )
        return cls(classes, relations, attributes, individuals, problems)

    def _check_schema(self, problems: list[str]) -> None:
        for name, concept in self._classes.items():
            if concept.parent is not None and concept.parent not in self._classes:
                problems.append(f"클래스 {name}: 부모 {concept.parent} 없음")
        for name in self._classes:
            seen = {name}
            current = self._classes[name].parent
            while current is not None and current in self._classes:
                if current in seen:
                    problems.append(f"클래스 {name}: 계층 순환")
                    break
                seen.add(current)
                current = self._classes[current].parent
        for relation in self._relation_types.values():
            for side, names in (("domain", relation.domain), ("range", relation.range)):
                if not names:
                    problems.append(f"관계 {relation.name}: {side} 비어 있음")
                for name in names - self._classes.keys():
                    problems.append(f"관계 {relation.name}: {side} 클래스 {name} 없음")
            if relation.inverse is not None and (
                relation.inverse in self._relation_types or relation.inverse == relation.name
            ):
                problems.append(f"관계 {relation.name}: 역방향 이름 {relation.inverse}가 정방향 이름과 충돌")
        inverse_names = [r.inverse for r in self._relation_types.values() if r.inverse]
        for name in {name for name in inverse_names if inverse_names.count(name) > 1}:
            problems.append(f"역방향 이름 {name} 중복")
        for attribute in self._attribute_types.values():
            if attribute.kind not in ATTRIBUTE_TYPES:
                problems.append(f"속성 {attribute.name}: 형 {attribute.kind!r}는 int·str·bool")
            for name in attribute.domain - self._classes.keys():
                problems.append(f"속성 {attribute.name}: domain 클래스 {name} 없음")
            if not attribute.domain:
                problems.append(f"속성 {attribute.name}: domain 비어 있음")
            if attribute.name in self._relation_types or attribute.name in self._inverse_of:
                problems.append(f"속성 {attribute.name}: 관계 이름과 충돌")
            if attribute.name in RESERVED_KEYS:
                problems.append(f"속성 {attribute.name}: 예약 키")
        for concept in self._classes.values():
            known = self._relation_types.keys() | self._attribute_types.keys()
            for name in concept.required - known:
                problems.append(f"클래스 {concept.name}: required {name}는 선언된 관계·속성 아님")

    def _check_individuals(self, problems: list[str]) -> None:
        for individual in self._individuals.values():
            where = f"개체 {individual.id}"
            if not ID_PATTERN.match(individual.id):
                problems.append(f"{where}: id 형식 `<종류>:<이름>` 위반")
            concept = self._classes.get(individual.class_name)
            if concept is None:
                problems.append(f"{where}: 클래스 {individual.class_name!r} 없음")
                continue
            if concept.abstract:
                problems.append(f"{where}: 추상 클래스 {concept.name}의 직접 개체")
            lineage = self.ancestors_of(concept.name)
            for name, value in individual.attributes.items():
                attribute = self._attribute_types.get(name)
                if attribute is None:
                    reason = (
                        "역방향 이름은 정방향으로만 선언"
                        if name in self._inverse_of
                        else "선언되지 않은 속성·관계"
                    )
                    problems.append(f"{where}: {reason} `{name}`")
                    continue
                if not attribute.domain & lineage:
                    problems.append(f"{where}: 속성 {name}는 {sorted(attribute.domain)} 개체 전용")
                expected = ATTRIBUTE_TYPES.get(attribute.kind)
                if expected is not None and (
                    not isinstance(value, expected) or (expected is int and isinstance(value, bool))
                ):
                    problems.append(f"{where}: 속성 {name}는 {attribute.kind}, 실제 {type(value).__name__}")
                elif attribute.values and value not in attribute.values:
                    problems.append(f"{where}: 속성 {name} 값 {value!r}는 {sorted(attribute.values)} 중 하나")
            for name, targets in individual.relations.items():
                relation = self._relation_types.get(name)
                if relation is None:
                    problems.append(f"{where}: 선언되지 않은 관계 `{name}`")
                    continue
                if not relation.domain & lineage:
                    problems.append(f"{where}: 관계 {name}의 domain은 {sorted(relation.domain)}")
                if len(set(targets)) != len(targets):
                    problems.append(f"{where}: 관계 {name} 대상 중복")
                if relation.functional and len(targets) > 1:
                    problems.append(f"{where}: functional 관계 {name} 대상 {len(targets)}개")
                for target in targets:
                    found = self._individuals.get(target)
                    if found is None:
                        problems.append(f"{where}: 관계 {name} 대상 {target} 없음")
                    elif found.class_name in self._classes and not relation.range & self.ancestors_of(
                        found.class_name
                    ):
                        problems.append(f"{where}: 관계 {name} 대상 {target}는 {sorted(relation.range)} 아님")
            required = frozenset().union(
                *(self._classes[name].required for name in lineage if name in self._classes)
            )
            for name in sorted(required):
                if name not in individual.attributes and not individual.relations.get(name):
                    problems.append(f"{where}: 필수 `{name}` 없음 ({concept.name})")

    def _build_children(self) -> dict[str, tuple[str, ...]]:
        children: dict[str, list[str]] = {}
        for concept in self._classes.values():
            if concept.parent is not None:
                children.setdefault(concept.parent, []).append(concept.name)
        return {name: tuple(sorted(items)) for name, items in children.items()}

    def _build_forward(self) -> dict[tuple[str, str], tuple[str, ...]]:
        return {
            (individual.id, name): tuple(sorted(targets))
            for individual in self._individuals.values()
            for name, targets in individual.relations.items()
        }

    def _build_backward(self) -> dict[tuple[str, str], tuple[str, ...]]:
        reverse: dict[tuple[str, str], list[str]] = {}
        for (subject, name), targets in self._forward.items():
            for target in targets:
                reverse.setdefault((target, name), []).append(subject)
        return {key: tuple(sorted(items)) for key, items in reverse.items()}

    @property
    def classes(self) -> Mapping[str, ConceptClass]:
        return MappingProxyType(self._classes)

    @property
    def relation_types(self) -> Mapping[str, RelationType]:
        return MappingProxyType(self._relation_types)

    @property
    def individuals(self) -> Mapping[str, Individual]:
        return MappingProxyType(self._individuals)

    def ancestors_of(self, class_name: str) -> frozenset[str]:
        """자신과 모든 상위 클래스."""
        found: set[str] = set()
        current: str | None = class_name
        while current is not None and current in self._classes and current not in found:
            found.add(current)
            current = self._classes[current].parent
        return frozenset(found)

    def descendants_of(self, class_name: str) -> frozenset[str]:
        """자신과 모든 하위 클래스."""
        found = {class_name}
        queue = deque([class_name])
        while queue:
            for child in self._children.get(queue.popleft(), ()):
                if child not in found:
                    found.add(child)
                    queue.append(child)
        return frozenset(found)

    def find_individual(self, ident: str) -> Individual | None:
        return self._individuals.get(ident)

    def get_individual(self, ident: str) -> Individual:
        try:
            return self._individuals[ident]
        except KeyError:
            raise KeyError(f"온톨로지에 없는 개체: {ident}") from None

    def is_a(self, ident: str, class_name: str) -> bool:
        individual = self.find_individual(ident)
        return individual is not None and class_name in self.ancestors_of(individual.class_name)

    def individuals_of(self, class_name: str) -> tuple[Individual, ...]:
        """클래스와 하위 클래스의 개체 (id 순)."""
        wanted = self.descendants_of(class_name)
        return tuple(
            sorted(
                (item for item in self._individuals.values() if item.class_name in wanted),
                key=lambda item: item.id,
            )
        )

    def attribute(
        self, ident: str, name: str, default: AttributeValue | None = None
    ) -> AttributeValue | None:
        return self.get_individual(ident).attributes.get(name, default)

    def related(self, ident: str, relation: str) -> tuple[str, ...]:
        """관계 대상 id (정렬). 관계 이름은 정방향 또는 역방향."""
        self.get_individual(ident)
        if relation in self._relation_types:
            return self._forward.get((ident, relation), ())
        if relation in self._inverse_of:
            return self._backward.get((ident, self._inverse_of[relation]), ())
        raise KeyError(f"선언되지 않은 관계: {relation}")

    def closure(self, ident: str, relation: str, within: str | None = None) -> tuple[str, ...]:
        """관계 이행 폐포(자신 제외, 너비 우선·거리 순, 같은 거리는 id 순). `within` = 순회 대상 클래스 제한."""
        return tuple(node for node, _ in self._walk(ident, relation, within))

    def shortest_path(
        self, source: str, target: str, relation: str, within: str | None = None
    ) -> tuple[str, ...]:
        """source → target 최단 경로(양 끝 포함). 없으면 빈 튜플. source == target은 (source,)."""
        self.get_individual(target)
        if source == target:
            self.get_individual(source)
            return (source,)
        parents: dict[str, str] = {}
        for node, parent in self._walk(source, relation, within):
            parents[node] = parent
            if node == target:
                path = [node]
                while path[-1] != source:
                    path.append(parents[path[-1]])
                return tuple(reversed(path))
        return ()

    def _walk(self, start: str, relation: str, within: str | None) -> Iterable[tuple[str, str]]:
        allowed = self.descendants_of(within) if within is not None else None
        seen = {start}
        queue = deque([start])
        while queue:
            current = queue.popleft()
            for node in self.related(current, relation):
                if node in seen:
                    continue
                if allowed is not None and self._individuals[node].class_name not in allowed:
                    continue
                seen.add(node)
                queue.append(node)
                yield node, current


def _index(
    items: Iterable[Any], kind: str, problems: list[str], key: Any = lambda item: item.name
) -> dict[str, Any]:
    index: dict[str, Any] = {}
    for item in items:
        name = key(item)
        if not name:
            problems.append(f"{kind} 이름 비어 있음")
        elif name in index:
            problems.append(f"{kind} {name} 중복")
        else:
            index[name] = item
    return index
