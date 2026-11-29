"""운영 지식 (P6-01~P6-03): 서명·유사도, 경험 추출(정답 미참조), 버전·승인, 승인된 지식만 조회, Planner 주입.

LLM = 고정 응답 대역(FixedResponseLanguageModel). Investigation = 실제 Agent 흐름 + 메모리 저장소(test_investigation_agent World).
"""

import json
from pathlib import Path
from uuid import uuid4

import pytest
from in_memory_investigation import FixedResponseLanguageModel
from in_memory_knowledge import InMemoryKnowledgeRepository
from test_investigation_agent import SCHEMA, TRACE, World, plan_json
from test_judgment_export_contract import schema_errors

from incident_intelligence.investigation.application.export_investigations import export_investigations
from incident_intelligence.investigation.application.fault_injection import FaultInjector
from incident_intelligence.investigation.application.planner import Planner
from incident_intelligence.investigation.application.run_investigation import AgentSettings, RunInvestigation
from incident_intelligence.investigation.application.tools import LOGS_SEARCH, TRACE_SPAN_PATH
from incident_intelligence.investigation.domain.fault_profile import FaultProfile
from incident_intelligence.investigation.domain.finding import ToolCall
from incident_intelligence.investigation.domain.investigation import (
    InvestigationMode,
    InvestigationStatus,
    StepKind,
)
from incident_intelligence.investigation.domain.knowledge_hint import KnowledgeHint, KnowledgeMode
from incident_intelligence.investigation.domain.plan import planner_output_schema
from incident_intelligence.knowledge.application.export_knowledge import export_knowledge
from incident_intelligence.knowledge.application.extract_knowledge import ExtractKnowledge
from incident_intelligence.knowledge.application.retrieve_knowledge import RetrieveKnowledge
from incident_intelligence.knowledge.application.review_knowledge import (
    ReviewDecision,
    ReviewKnowledge,
    StaleDecisionError,
)
from incident_intelligence.knowledge.domain.extraction import (
    FAULT_INJECTED,
    KNOWLEDGE_INJECTED,
    NOT_CONCLUDED,
    UNVERIFIED_MODE,
)
from incident_intelligence.knowledge.domain.knowledge import (
    IncidentSignature,
    InvalidReviewError,
    KnowledgeKind,
    KnowledgeStatus,
    similarity,
    tokens,
)

APPROVED, REJECTED = KnowledgeStatus.APPROVED, KnowledgeStatus.REJECTED
CONTRACTS = Path(__file__).resolve().parents[2] / "contracts/events"
EXPORT_SCHEMA = json.loads((CONTRACTS / "knowledge-export.v1.schema.json").read_text(encoding="utf-8"))
REVIEW_SCHEMA = json.loads((CONTRACTS / "knowledge-review.v1.schema.json").read_text(encoding="utf-8"))


class Memory:
    """World(Incident 1건) + 지식 저장소. 학습 묶음 label로 조사 → 추출 → 검토 → 조회."""

    def __init__(self) -> None:
        self.world = World()
        self.repository = InMemoryKnowledgeRepository()
        self.retrieval = RetrieveKnowledge(self.repository)

    def runner(self, model: FixedResponseLanguageModel, max_rounds: int = 1) -> RunInvestigation:
        world = self.world
        executor = world.executor()
        planner = Planner(model, executor.describe(), planner_output_schema(executor.allowed))
        settings = AgentSettings(max_rounds=max_rounds, lease_seconds=60)
        return RunInvestigation(
            world.repository,
            world.contexts(),
            executor,
            planner,
            settings,
            owner="worker-1",
            clock=world.clock,
            knowledge=self.retrieval,
        )

    def investigate(
        self,
        model: FixedResponseLanguageModel,
        label: str = "train",
        mode: str = "safe",
        knowledge: KnowledgeMode = KnowledgeMode.NONE,
        profile: FaultProfile | None = None,
        max_rounds: int = 1,
    ):
        runner = self.runner(model, max_rounds)
        created = runner.create(self.world.incident_id, InvestigationMode(mode), label, profile, knowledge)
        return runner.execute(created.investigation_id)

    def extract(self, label: str = "train"):
        return ExtractKnowledge(self.world.repository, self.world.contexts(), self.repository).execute(label)

    def approve_all(self) -> None:
        review = ReviewKnowledge(self.repository)
        for item in self.repository.list_items(KnowledgeStatus.CANDIDATE):
            review.execute(item.knowledge_id, APPROVED, "tester", "ok")


def victim_hypothesis(world: World) -> dict:
    """같은 trace 경로의 호출 측(피해자) 가설: 검증에서 downstream_attributed로 기각."""
    context = world.contexts().build(world.incident_id)
    trace = world.executor().execute(
        context, ToolCall(TRACE_SPAN_PATH, {"trace_id": TRACE}), FaultInjector(None, "k", 1)
    )
    other = next(f for f in trace.findings if f.anomalous and "usage-service" not in f.services)
    return {
        "service": next(iter(other.services)),
        "mechanism": "timeout",
        "confidence": 0.95,
        "evidence_ids": [other.evidence_id],
    }


@pytest.fixture
def memory() -> Memory:
    return Memory()


def test_signature_tokens_drop_methods_versions_and_placeholders() -> None:
    signature = IncidentSignature(
        "UPSTREAM_TIMEOUT | quota <num> exceeded <hex>",
        "usage-service",
        "POST /v1/quota-reservations",
        "timeout",
    )

    assert signature.operation_tokens == ("quota", "reservations")
    assert signature.fingerprint_tokens == ("exceeded", "quota", "timeout", "upstream")
    assert tokens("GET /v2/chat") == ("chat",)


def test_similarity_requires_same_error_type_and_shared_operation_token() -> None:
    stored = IncidentSignature(
        "UPSTREAM_TIMEOUT | quota exceeded", "usage-service", "POST /v1/quota", "timeout"
    )

    same = similarity(stored, stored)
    partial = similarity(
        stored, IncidentSignature("X | other", "s", "POST /v1/quota-reservations", "timeout")
    )

    assert same == 2.0 and partial is not None and 0 < partial < same
    assert (
        similarity(stored, IncidentSignature("UPSTREAM_TIMEOUT", "s", "POST /v1/quota", "http_500")) is None
    )
    assert similarity(stored, IncidentSignature("UPSTREAM_TIMEOUT", "s", "POST /v1/chat", "timeout")) is None


def test_signature_comes_from_context_without_candidate_part(memory: Memory) -> None:
    context = memory.world.contexts().build(memory.world.incident_id)
    context = type(context)(
        **{**context.__dict__, "fingerprint": "UPSTREAM_TIMEOUT | 504 | root_cause=a b c"}
    )

    signature = IncidentSignature.from_context(context)

    assert signature is not None and signature.fingerprint == "UPSTREAM_TIMEOUT | 504"
    assert (signature.service, signature.error_type) == ("usage-service", "http_500")


def test_extracts_episode_strategy_and_refutation_without_answer_in_strategy(memory: Memory) -> None:
    result = memory.investigate(
        FixedResponseLanguageModel(plan_json(extra=[victim_hypothesis(memory.world)]))
    )
    assert result.status is InvestigationStatus.COMPLETED

    extraction = memory.extract()

    assert extraction.to_dict()["created"] == {"EPISODE": 1, "REFUTATION": 1, "STRATEGY": 1}
    by_kind = {item.kind: item for item in memory.repository.list_items()}
    episode, strategy, refutation = (by_kind[k] for k in KnowledgeKind)
    assert all(item.status is KnowledgeStatus.CANDIDATE and item.version == 1 for item in by_kind.values())
    assert episode.content["root_cause"]["service"] == "usage-service"
    assert episode.content["cited_evidence_kinds"] == ["trace"] and episode.content["evidence_summaries"]
    # 전략 = 인용 근거를 낸 도구 순서만 (원인 서비스·서비스 이름 미포함)
    assert strategy.content["tool_order"] == [TRACE_SPAN_PATH]
    assert strategy.claim_service is None and "usage-service" not in json.dumps(strategy.content)
    assert refutation.content["reason"] == "downstream_attributed"
    assert refutation.content["evidence_kinds"] == ["trace"]  # 하위 귀속 trace 근거
    assert refutation.claim_service == victim_hypothesis(memory.world)["service"]
    assert {s.investigation_id for s in episode.sources} == {result.investigation_id}
    assert episode.sources[0].root_cause_service == "usage-service"


def test_extraction_skips_unverified_faulted_knowledge_runs_and_failures(memory: Memory) -> None:
    memory.investigate(FixedResponseLanguageModel(plan_json()), mode="a0")
    memory.investigate(FixedResponseLanguageModel("not json"))
    profile = FaultProfile.from_mapping({"name": "tool-noise", "tools": {LOGS_SEARCH: {"error_rate": 0.0}}})
    memory.investigate(FixedResponseLanguageModel(plan_json()), profile=profile)
    memory.investigate(FixedResponseLanguageModel(plan_json()), knowledge=KnowledgeMode.EPISODES)

    extraction = memory.extract()

    assert extraction.skipped == {
        UNVERIFIED_MODE: 1,
        NOT_CONCLUDED: 1,
        FAULT_INJECTED: 1,
        KNOWLEDGE_INJECTED: 1,
    }
    assert memory.repository.list_items() == []


def test_reextraction_is_idempotent_and_new_content_creates_next_version(memory: Memory) -> None:
    memory.investigate(FixedResponseLanguageModel(plan_json()))
    memory.extract()
    memory.investigate(FixedResponseLanguageModel(plan_json()))  # 같은 내용, 다른 출처

    again = memory.extract()

    assert again.created == {} and again.merged == 2 and again.unchanged == 2
    episode = memory.repository.list_items(kind=KnowledgeKind.EPISODE)[0]
    assert len(episode.sources) == 2
    memory.approve_all()
    other_mechanism = plan_json().replace("connection pool exhaustion", "pool wait")
    memory.investigate(FixedResponseLanguageModel(other_mechanism))
    third = memory.extract()

    assert third.created == {"EPISODE": 1}  # 메커니즘이 달라진 같은 키 → 버전 2, 전략은 같은 내용(검토 완료)
    versions = memory.repository.versions(KnowledgeKind.EPISODE, episode.key)
    assert [(v.version, v.status) for v in versions] == [(2, KnowledgeStatus.CANDIDATE), (1, APPROVED)]


def test_review_transitions_and_stale_or_invalid_decisions(memory: Memory) -> None:
    memory.investigate(FixedResponseLanguageModel(plan_json()))
    memory.extract()
    episode = memory.repository.list_items(kind=KnowledgeKind.EPISODE)[0]
    strategy = memory.repository.list_items(kind=KnowledgeKind.STRATEGY)[0]
    review = ReviewKnowledge(memory.repository)

    with pytest.raises(StaleDecisionError):
        review.execute(episode.knowledge_id, APPROVED, "tester", "ok", version=2)
    approved = review.execute(episode.knowledge_id, APPROVED, "tester", "ok", version=1)
    withdrawn = review.execute(episode.knowledge_id, REJECTED, "tester", "superseded")
    with pytest.raises(InvalidReviewError):
        review.execute(episode.knowledge_id, APPROVED, "tester", "again")
    batch = review.apply(
        [
            ReviewDecision(strategy.knowledge_id, 1, APPROVED, "train-reviewer", "source_cause_correct"),
            ReviewDecision(strategy.knowledge_id, 1, APPROVED, "train-reviewer", "duplicate"),
            ReviewDecision(uuid4(), 1, REJECTED, "train-reviewer", "x"),
        ]
    )

    assert approved.status is APPROVED and withdrawn.status is REJECTED
    assert [(r.from_status, r.to_status) for r in memory.repository.list_reviews(episode.knowledge_id)] == [
        (KnowledgeStatus.CANDIDATE, APPROVED),
        (APPROVED, REJECTED),
    ]
    assert batch.to_dict() == {
        "applied": {"APPROVED": 1},
        "refused": {"invalid_transition": 1, "not_found": 1},
    }
    with pytest.raises(ValueError, match="APPROVED"):
        ReviewDecision.from_dict(
            {
                "knowledge_id": str(uuid4()),
                "version": 1,
                "outcome": "CANDIDATE",
                "reviewer": "r",
                "reason": "x",
            }
        )


def test_only_approved_latest_versions_of_requested_kinds_are_retrieved(memory: Memory) -> None:
    memory.investigate(FixedResponseLanguageModel(plan_json(extra=[victim_hypothesis(memory.world)])))
    memory.extract()
    context = memory.world.contexts().build(memory.world.incident_id)

    assert memory.retrieval.retrieve(context, KnowledgeMode.STRATEGIES_REFUTATIONS) == []  # CANDIDATE만 존재
    memory.approve_all()
    episodes = memory.retrieval.retrieve(context, KnowledgeMode.EPISODES)
    strategies = memory.retrieval.retrieve(context, KnowledgeMode.STRATEGIES)
    both = memory.retrieval.retrieve(context, KnowledgeMode.STRATEGIES_REFUTATIONS)

    assert [h.kind for h in episodes] == ["EPISODE"] and episodes[0].services == ("usage-service",)
    assert [h.kind for h in strategies] == ["STRATEGY"] and strategies[0].services == ()
    assert [h.kind for h in both] == ["STRATEGY", "REFUTATION"]
    assert memory.retrieval.retrieve(context, KnowledgeMode.NONE) == []
    other = type(context)(**{**context.__dict__, "root_cause_candidate": None})
    assert memory.retrieval.retrieve(other, KnowledgeMode.EPISODES) == []


def test_strategy_mode_follows_tool_order_and_injects_no_service_names(memory: Memory) -> None:
    memory.investigate(FixedResponseLanguageModel(plan_json()))
    memory.extract()
    memory.approve_all()
    baseline_model = FixedResponseLanguageModel(plan_json())
    baseline = memory.investigate(baseline_model, label="eval-none")
    model = FixedResponseLanguageModel(plan_json())

    result = memory.investigate(model, label="eval-strategies", knowledge=KnowledgeMode.STRATEGIES)

    assert result.status is InvestigationStatus.COMPLETED
    assert baseline.decision["tool_calls"] == 4 and result.decision["tool_calls"] == 1  # trace만 조회
    tools = [
        s.tool for s in memory.world.repository.list_steps(result.investigation_id) if s.kind is StepKind.TOOL
    ]
    assert tools == [TRACE_SPAN_PATH]
    payload = json.loads(model.calls[0][1]["content"])
    assert payload["knowledge"] == [
        {
            "kind": "investigation_strategy",
            "tool_order": [TRACE_SPAN_PATH],
            "applies_when": {
                "error_type": "http_500",
                "metric_signal_kinds": [],
                "has_trace": True,
                "candidate_selection": "PRIMARY",
            },
            "cited_evidence_kinds": ["trace"],
        }
    ]
    assert "knowledge" in model.calls[0][0]["content"]
    # 지식 없음 = Phase 4와 같은 프롬프트 (지식 규칙·항목 미포함)
    assert "knowledge" not in baseline_model.calls[0][0]["content"]
    assert "knowledge" not in json.loads(baseline_model.calls[0][1]["content"])
    (item,) = result.decision["knowledge_items"]
    assert item["kind"] == "STRATEGY" and item["services"] == [] and item["version"] == 1


def test_episode_mode_injects_past_root_cause_and_export_records_knowledge(memory: Memory) -> None:
    memory.investigate(FixedResponseLanguageModel(plan_json()))
    memory.extract()
    memory.approve_all()
    model = FixedResponseLanguageModel(plan_json())

    result = memory.investigate(model, label="eval-episodes", knowledge=KnowledgeMode.EPISODES)

    payload = json.loads(model.calls[0][1]["content"])
    assert payload["knowledge"][0]["past_root_cause"]["service"] == "usage-service"
    assert "knowledge_id" not in json.dumps(payload["knowledge"])  # 근거 ID와 혼동 방지
    assert result.decision["tool_calls"] == 4  # 전략 없음 = 규칙 계획
    context_step = memory.world.repository.list_steps(result.investigation_id)[0]
    assert context_step.output["knowledge"]["mode"] == "episodes"
    records = {r["label"]: r for r in export_investigations(memory.world.repository)}
    assert records["eval-episodes"]["knowledge_mode"] == "episodes"
    assert records["eval-episodes"]["knowledge_items"][0]["services"] == ["usage-service"]
    assert records["train"]["knowledge_mode"] == "none" and records["train"]["knowledge_items"] == []
    for record in records.values():
        assert schema_errors(record, SCHEMA) == []


def test_knowledge_mode_without_source_is_rejected_and_unmatched_falls_back(memory: Memory) -> None:
    bare = memory.world.runner(FixedResponseLanguageModel(plan_json()))
    with pytest.raises(ValueError, match="지식 조회"):
        bare.create(memory.world.incident_id, InvestigationMode.SAFE, "x", knowledge=KnowledgeMode.EPISODES)

    result = memory.investigate(FixedResponseLanguageModel(plan_json()), knowledge=KnowledgeMode.STRATEGIES)

    assert result.decision["knowledge_items"] == [] and result.decision["tool_calls"] == 4


def test_knowledge_hint_keeps_strategy_free_of_services() -> None:
    with pytest.raises(ValueError, match="strategy"):
        KnowledgeHint("k", "STRATEGY", 1, {}, services=("usage-service",))
    with pytest.raises(ValueError, match="tool_order"):
        KnowledgeHint("k", "EPISODE", 1, {}, tool_order=(LOGS_SEARCH,))
    assert KnowledgeMode.STRATEGIES_REFUTATIONS.kinds == {"STRATEGY", "REFUTATION"}
    assert KnowledgeMode.STRATEGIES.kinds == {"STRATEGY"}  # 전략 방식은 과거 원인(EPISODE) 미주입


def test_export_records_claims_and_sources(memory: Memory) -> None:
    memory.investigate(FixedResponseLanguageModel(plan_json()))
    memory.extract()

    records = export_knowledge(memory.repository, KnowledgeStatus.CANDIDATE)

    episode = next(r for r in records if r["kind"] == "EPISODE")
    strategy = next(r for r in records if r["kind"] == "STRATEGY")
    assert episode["claim_service"] == "usage-service" and strategy["claim_service"] is None
    assert episode["sources"][0]["root_cause_service"] == "usage-service"
    assert episode["sources"][0]["incident_started_at"].endswith("+00:00")
    assert all(schema_errors(record, EXPORT_SCHEMA) == [] for record in records)
    assert list(episode) == list(EXPORT_SCHEMA["properties"])  # 필드 순서 = 계약 순서
    assert schema_errors(EXPORT_SCHEMA["examples"][0], EXPORT_SCHEMA) == []


def test_review_decision_contract_example_parses() -> None:
    example = REVIEW_SCHEMA["examples"][0]

    decision = ReviewDecision.from_dict(example)

    assert schema_errors(example, REVIEW_SCHEMA) == []
    assert decision.outcome is APPROVED and decision.version == 1
