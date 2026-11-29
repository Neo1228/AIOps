"""V0010: 지식 저장·버전·출처, 조건부 검토 전이, 최신 APPROVED 버전 서명 유사도 조회 (PostgreSQL = 메모리 대역 규칙)."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from in_memory_knowledge import InMemoryKnowledgeRepository

from incident_intelligence.knowledge.adapters.postgres_knowledge_repository import PostgresKnowledgeRepository
from incident_intelligence.knowledge.domain.knowledge import (
    IncidentSignature,
    KnowledgeEntry,
    KnowledgeKind,
    KnowledgeReview,
    KnowledgeStatus,
    SourceInvestigation,
)

pytestmark = pytest.mark.integration

T0 = datetime(2026, 11, 29, 3, 0, tzinfo=UTC)
POOL = IncidentSignature(
    "UPSTREAM_TIMEOUT | quota reservation failed", "usage-service", "POST /v1/quota-reservations", "timeout"
)


def source(run_id: str = "r-1") -> SourceInvestigation:
    return SourceInvestigation(uuid4(), run_id, uuid4(), T0, "train", "usage-service")


def item(
    signature: IncidentSignature = POOL,
    kind: KnowledgeKind = KnowledgeKind.EPISODE,
    version: int = 1,
    status: KnowledgeStatus = KnowledgeStatus.APPROVED,
    key: str | None = None,
    minutes: int = 0,
) -> KnowledgeEntry:
    contents = {
        KnowledgeKind.EPISODE: {
            "root_cause": {"service": "usage-service", "mechanism": f"pool v{version}"},
            "cited_evidence_kinds": ["trace"],
            "evidence_summaries": [],
        },
        KnowledgeKind.STRATEGY: {
            "tool_order": ["trace.span_path"],
            "applies_when": {"error_type": signature.error_type},
            "cited_evidence_kinds": ["trace"],
        },
        KnowledgeKind.REFUTATION: {
            "rejected_hypothesis": {"service": "agent-orchestrator", "mechanism": "timeout"},
            "reason": "downstream_attributed",
            "evidence_kinds": ["trace"],
        },
    }
    at = T0 + timedelta(minutes=minutes)
    return KnowledgeEntry(
        uuid4(),
        kind,
        key or f"{signature.key} {kind}",
        version,
        status,
        signature,
        contents[kind],
        (source(),),
        at,
        at,
    )


def test_items_keep_versions_sources_and_jsonb_content(connection) -> None:
    repository = PostgresKnowledgeRepository(connection)
    first = item(status=KnowledgeStatus.CANDIDATE)
    second = replace(item(version=2, key=first.key), sources=())
    repository.add(first)
    repository.add(second)
    extra = source("r-2")

    assert repository.add_source(first.knowledge_id, extra) is True
    assert repository.add_source(first.knowledge_id, extra) is False
    versions = repository.versions(KnowledgeKind.EPISODE, first.key)
    assert [v.version for v in versions] == [2, 1]
    stored = repository.get(first.knowledge_id)
    assert stored is not None and stored.content == first.content and len(stored.sources) == 2
    assert stored.content_hash == first.content_hash and stored.signature == POOL
    assert [i.version for i in repository.list_items(KnowledgeStatus.CANDIDATE)] == [1]
    with pytest.raises(Exception):  # noqa: B017 — (종류, 키, 버전) 유일 제약
        repository.add(replace(item(key=first.key), knowledge_id=uuid4()))


def test_review_is_conditional_on_status_and_version(connection) -> None:
    repository = PostgresKnowledgeRepository(connection)
    candidate = item(status=KnowledgeStatus.CANDIDATE)
    repository.add(candidate)

    def review(version: int, from_status: KnowledgeStatus, to_status: KnowledgeStatus) -> bool:
        return repository.review(
            KnowledgeReview(candidate.knowledge_id, version, from_status, to_status, "tester", "r", T0)
        )

    assert review(2, KnowledgeStatus.CANDIDATE, KnowledgeStatus.APPROVED) is False  # 버전 불일치
    assert review(1, KnowledgeStatus.CANDIDATE, KnowledgeStatus.APPROVED) is True
    assert review(1, KnowledgeStatus.CANDIDATE, KnowledgeStatus.REJECTED) is False  # 선행 검토 반영됨
    assert review(1, KnowledgeStatus.APPROVED, KnowledgeStatus.REJECTED) is True
    stored = repository.get(candidate.knowledge_id)
    assert stored is not None and stored.status is KnowledgeStatus.REJECTED
    assert [r.to_status for r in repository.list_reviews(candidate.knowledge_id)] == [
        KnowledgeStatus.APPROVED,
        KnowledgeStatus.REJECTED,
    ]


def test_similarity_search_matches_domain_rule_on_latest_approved_versions(connection) -> None:
    postgres = PostgresKnowledgeRepository(connection)
    memory = InMemoryKnowledgeRepository()
    near = IncidentSignature("UPSTREAM_TIMEOUT | quota denied", "usage-service", "POST /v1/quota", "timeout")
    other_error = replace(POOL, error_type="http_500")
    other_operation = replace(POOL, operation="POST /v1/chat/completions")
    old = item(minutes=1)
    items = [
        old,
        item(version=2, key=old.key, minutes=2),  # 최신 APPROVED 버전 → old 대신 조회
        item(version=3, key=old.key, status=KnowledgeStatus.REJECTED, minutes=3),
        item(near, minutes=4),
        item(other_error, minutes=5),
        item(other_operation, minutes=6),
        item(status=KnowledgeStatus.CANDIDATE, key="unreviewed", minutes=7),
        item(kind=KnowledgeKind.STRATEGY, minutes=8),
        item(near, kind=KnowledgeKind.STRATEGY, minutes=9),
        item(kind=KnowledgeKind.REFUTATION, minutes=10),
    ]
    for entry in items:
        postgres.add(entry)
        memory.add(entry)
    kinds = [KnowledgeKind.EPISODE, KnowledgeKind.STRATEGY, KnowledgeKind.REFUTATION]

    found = postgres.find_similar(POOL, kinds, 1)
    expected = memory.find_similar(POOL, kinds, 1)
    wide = postgres.find_similar(POOL, [KnowledgeKind.EPISODE], 5)

    assert [(i.knowledge_id, score) for i, score in found] == [
        (i.knowledge_id, score) for i, score in expected
    ]
    assert [(i.kind, i.version, score) for i, score in found] == [
        (KnowledgeKind.EPISODE, 2, 2.0),
        (KnowledgeKind.REFUTATION, 1, 2.0),
        (KnowledgeKind.STRATEGY, 1, 2.0),
    ]
    assert [(i.signature, i.version) for i, _ in wide] == [(POOL, 2), (near, 1)]
    assert [(i.knowledge_id, s) for i, s in wide] == [
        (i.knowledge_id, s) for i, s in memory.find_similar(POOL, [KnowledgeKind.EPISODE], 5)
    ]
