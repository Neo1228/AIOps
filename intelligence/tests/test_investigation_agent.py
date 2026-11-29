"""Investigation Agent 흐름 (P4-01~P4-03): Context Builder, 도구, Planner 검증·재요청, 근거 검증, 결정, 장애 주입, 복구.

LLM = 고정 응답 대역(FixedResponseLanguageModel, 형식 오류 응답 포함). 도구 = 실제 구현 + 메모리 저장소·고정 trace.
"""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
from factories import make_event
from in_memory_change_tracking import InMemoryChangeRepository
from in_memory_evidence import FixedMetricSnapshotSource, FixedTraceSource, InMemoryEvidenceRepository
from in_memory_ingestion import InMemoryEventRepository
from in_memory_investigation import UNAVAILABLE, FixedResponseLanguageModel, InMemoryInvestigationRepository
from otlp_fixtures import pool_timeout_trace
from test_judgment_export_contract import schema_errors

from incident_intelligence.change_tracking.domain.change import ChangeEvent, ChangeKind, ChangeSource
from incident_intelligence.correlation.application.ports import JudgedEvent
from incident_intelligence.correlation.domain.fingerprint import FingerprintMethod
from incident_intelligence.correlation.domain.incident_root_cause import CandidateSelection
from incident_intelligence.correlation.domain.judgment import Decision, EvidenceRef, JudgmentEvidence
from incident_intelligence.evidence.adapters.otlp_trace_file import spans_of_document
from incident_intelligence.evidence.domain.evidence import (
    EventEvidence,
    EvidenceKind,
    RootCauseCandidate,
    SpanStep,
    TraceLink,
)
from incident_intelligence.evidence.domain.trace import TraceIndex
from incident_intelligence.ingestion.domain.event import ErrorCategory, ObservationRun
from incident_intelligence.investigation.application.build_context import BuildContext, IncidentNotFoundError
from incident_intelligence.investigation.application.export_investigations import export_investigations
from incident_intelligence.investigation.application.planner import Planner
from incident_intelligence.investigation.application.run_investigation import (
    AgentSettings,
    RecoverInvestigations,
    RunInvestigation,
    initial_plan,
)
from incident_intelligence.investigation.application.tools import (
    CHANGES_CANDIDATES,
    LOGS_SEARCH,
    METRICS_SIGNALS,
    TRACE_SPAN_PATH,
    ChangeCandidatesTool,
    LogSearchTool,
    MetricSignalsTool,
    ToolExecutor,
    TraceSpanPathTool,
)
from incident_intelligence.investigation.domain.fault_profile import FaultProfile
from incident_intelligence.investigation.domain.finding import FindingKind, evidence_id
from incident_intelligence.investigation.domain.investigation import (
    InvestigationMode,
    InvestigationStatus,
    StepKind,
    StepOutcome,
)
from incident_intelligence.investigation.domain.plan import planner_output_schema

T0 = datetime(2026, 11, 29, 3, 0, tzinfo=UTC)
RUN = "r-1"
TRACE = "e69b0a83e6f93594d8cbbd7f4a0b050b"
TRACE_EVIDENCE = evidence_id(FindingKind.TRACE, TRACE)
CANDIDATE = RootCauseCandidate("usage-service", "POST /v1/quota-reservations", "http_500")
SCHEMA = json.loads(
    (Path(__file__).resolve().parents[2] / "contracts/events/investigation-export.v1.schema.json").read_text(
        encoding="utf-8"
    )
)


class Killed(BaseException):
    """강제 종료 대역 (os._exit 대신, 일반 예외 처리에 잡히지 않도록 BaseException)."""


class Clock:
    def __init__(self) -> None:
        self.now = T0 + timedelta(hours=1)

    def __call__(self) -> datetime:
        self.now += timedelta(milliseconds=10)
        return self.now


class FixedJudgments:
    def __init__(self, judged: list[JudgedEvent]) -> None:
        self.judged = judged

    def list_judged_events(self, method: FingerprintMethod, decisions=None) -> list[JudgedEvent]:
        assert method is FingerprintMethod.A7
        return list(self.judged)


def plan_json(
    service: str = "usage-service",
    refs: list[str] | None = None,
    confidence: float = 0.8,
    plan: list[dict[str, Any]] | None = None,
    extra: list[dict[str, Any]] | None = None,
) -> str:
    hypotheses = [
        {
            "service": service,
            "mechanism": "connection pool exhaustion",
            "confidence": confidence,
            "evidence_ids": [TRACE_EVIDENCE] if refs is None else refs,
        }
    ] + (extra or [])
    return json.dumps({"hypotheses": hypotheses, "plan": plan or []})


class World:
    """a7 Incident 1건(사용량 서비스 원인 후보, trace 1개) + 오류 로그 + 후보 변경."""

    def __init__(self, tmp_path: Path | None = None) -> None:
        self.incident_id = uuid4()
        event_id = uuid4()
        self.events = InMemoryEventRepository()
        self.events.save_run(ObservationRun(RUN, T0 - timedelta(minutes=1), T0 + timedelta(minutes=2)))
        self.events.add_events(
            [
                make_event(
                    RUN,
                    "logs/agent-orchestrator.log:3",
                    "quota reservation failed",
                    service="agent-orchestrator",
                    observed_at=T0 + timedelta(seconds=30),
                    trace_id=TRACE,
                ),
                make_event(
                    RUN,
                    "logs/usage-service.log:9",
                    "Connection is not available, request timed out",
                    service="usage-service",
                    observed_at=T0 + timedelta(seconds=29),
                    error_code=None,
                ),
            ]
        )
        judged = JudgedEvent(
            judgment_id=uuid4(),
            event_id=event_id,
            run_id=RUN,
            source="load.jsonl:1",
            observed_at=T0 + timedelta(seconds=30),
            service="load-generator",
            error_code="UPSTREAM_TIMEOUT",
            category=ErrorCategory.SYSTEM_FAILURE,
            message="504",
            method=FingerprintMethod.A7,
            fingerprint="UPSTREAM_TIMEOUT root_cause=usage-service",
            incident_id=self.incident_id,
            decision=Decision.NEW,
            repeat_of=None,
            processing_ms=0.1,
            llm_tokens=0,
            evidence=JudgmentEvidence(
                CANDIDATE,
                EvidenceRef(EvidenceKind.TRACE, TRACE, ("s1",)),
                CANDIDATE,
                CandidateSelection.PRIMARY,
                "a7-v2",
            ),
        )
        self.judgments = FixedJudgments([judged])
        self.evidence = InMemoryEvidenceRepository()
        self.evidence.replace_run(
            RUN,
            [
                EventEvidence(
                    event_id=event_id,
                    run_id=RUN,
                    kind=EvidenceKind.TRACE,
                    candidate=CANDIDATE,
                    collected_at=T0,
                    processing_ms=0.1,
                    trace_id=TRACE,
                    trace_link=TraceLink.EDGE_SPAN_TIME_MATCH,
                    span_path=(
                        SpanStep("s1", "agent-orchestrator", "op", 1.0, True),
                        SpanStep("s2", "usage-service", "op", 1.0, True),
                    ),
                )
            ],
        )
        self.changes = InMemoryChangeRepository()
        self.changes.add(
            ChangeEvent(
                change_id=UUID(int=7),
                kind=ChangeKind.SSM_PARAMETER,
                target_service="usage-service",
                key="/aiops/target/usage-service/db-max-pool-size",
                previous_value="10",
                new_value="2",
                version=26,
                changed_at=T0 - timedelta(seconds=5),
                actor=None,
                source=ChangeSource.RUN_CHANGE_LOG,
                source_ref="r-1/changes.jsonl:1",
            )
        )
        index = TraceIndex(span for doc in pool_timeout_trace(TRACE, T0) for span in spans_of_document(doc))
        self.traces = FixedTraceSource({RUN: index})
        self.metrics = FixedMetricSnapshotSource({})
        self.repository = InMemoryInvestigationRepository()
        self.clock = Clock()
        self.exits: list[int] = []

    def contexts(self) -> BuildContext:
        return BuildContext(self.judgments, self.evidence, self.changes)

    def executor(self, timeout: float = 5.0) -> ToolExecutor:
        return ToolExecutor(
            [
                LogSearchTool(self.events),
                TraceSpanPathTool(self.traces),
                MetricSignalsTool(self.metrics),
                ChangeCandidatesTool(self.changes, 300),
            ],
            timeout_seconds=timeout,
        )

    def runner(
        self, model: FixedResponseLanguageModel, max_rounds: int = 3, kill: bool = False
    ) -> RunInvestigation:
        executor = self.executor()
        planner = Planner(model, executor.describe(), planner_output_schema(executor.allowed))

        def exit_process(code: int) -> None:
            self.exits.append(code)
            if kill:
                raise Killed(code)

        return RunInvestigation(
            self.repository,
            self.contexts(),
            executor,
            planner,
            AgentSettings(max_rounds=max_rounds, lease_seconds=60),
            owner="worker-1",
            clock=self.clock,
            exit_process=exit_process,
        )

    def investigate(
        self,
        model: FixedResponseLanguageModel,
        mode: str = "safe",
        profile: FaultProfile | None = None,
        **kwargs: Any,
    ):
        runner = self.runner(model, **kwargs)
        created = runner.create(self.incident_id, InvestigationMode(mode), "test", profile)
        return runner.execute(created.investigation_id)


@pytest.fixture
def world() -> World:
    return World()


def test_context_builder_uses_a7_candidate_trace_and_b1_changes(world: World) -> None:
    context = world.contexts().build(world.incident_id)

    assert context.root_cause_candidate == CANDIDATE and context.selection == "PRIMARY"
    assert context.trace_ids == (TRACE,)
    assert context.path_services == ("agent-orchestrator", "usage-service")
    assert [ranked.change.target_service for ranked in context.change_candidates] == ["usage-service"]
    assert context.event_counts == {"load-generator": 1}
    assert "evidence_id" not in json.dumps(context.to_prompt())
    with pytest.raises(IncidentNotFoundError):
        world.contexts().build(uuid4())


def test_initial_plan_is_rule_based_over_allow_list(world: World) -> None:
    context = world.contexts().build(world.incident_id)

    calls = initial_plan(
        context, frozenset({TRACE_SPAN_PATH, LOGS_SEARCH, METRICS_SIGNALS, CHANGES_CANDIDATES})
    )

    assert [call.tool for call in calls] == [
        TRACE_SPAN_PATH,
        METRICS_SIGNALS,
        LOGS_SEARCH,
        CHANGES_CANDIDATES,
    ]
    assert calls[0].args == {"trace_id": TRACE}


def test_tools_return_findings_with_stable_evidence_ids(world: World) -> None:
    from incident_intelligence.investigation.application.fault_injection import FaultInjector
    from incident_intelligence.investigation.domain.finding import ToolCall

    context = world.contexts().build(world.incident_id)
    executor = world.executor()
    trace = executor.execute(
        context, ToolCall(TRACE_SPAN_PATH, {"trace_id": TRACE}), FaultInjector(None, "k")
    )
    logs = executor.execute(
        context, ToolCall(LOGS_SEARCH, {"service": "usage-service"}), FaultInjector(None, "k")
    )
    changes = executor.execute(context, ToolCall(CHANGES_CANDIDATES, {}), FaultInjector(None, "k"))
    metrics = executor.execute(context, ToolCall(METRICS_SIGNALS, {}), FaultInjector(None, "k"))
    missing = executor.execute(
        context, ToolCall(TRACE_SPAN_PATH, {"trace_id": "f" * 32}), FaultInjector(None, "k")
    )

    assert trace.outcome is StepOutcome.OK
    cause = [f for f in trace.findings if f.kind is FindingKind.TRACE]
    assert cause and cause[0].evidence_id == TRACE_EVIDENCE and cause[0].services == {"usage-service"}
    assert any(f.kind is FindingKind.SPAN and f.supports("usage-service") for f in trace.findings)
    assert [f.services for f in logs.findings] == [frozenset({"usage-service"})]
    assert changes.findings[0].evidence_id == evidence_id(FindingKind.CHANGE, f"change/{UUID(int=7)}")
    assert metrics.outcome is StepOutcome.NOT_FOUND and metrics.error == "metric_snapshots_absent"
    assert missing.outcome is StepOutcome.NOT_FOUND and missing.error == "trace_not_found"
    assert missing.attempts == 1  # 데이터 부재는 재시도 없음


def test_executor_rejects_tools_outside_allow_list_and_invalid_args(world: World) -> None:
    from incident_intelligence.investigation.application.fault_injection import FaultInjector
    from incident_intelligence.investigation.domain.finding import ToolCall

    context = world.contexts().build(world.incident_id)
    executor = world.executor()

    shell = executor.execute(context, ToolCall("shell.exec", {"cmd": "rm -rf /"}), FaultInjector(None, "k"))
    bad = executor.execute(context, ToolCall(TRACE_SPAN_PATH, {"trace": TRACE}), FaultInjector(None, "k"))

    assert shell.outcome is StepOutcome.REJECTED and shell.attempts == 0
    assert bad.outcome is StepOutcome.REJECTED and "missing trace_id" in (bad.error or "")


def test_executor_times_out_slow_tool_and_retries_limited_times(world: World) -> None:
    import threading

    from incident_intelligence.investigation.application.fault_injection import FaultInjector
    from incident_intelligence.investigation.domain.finding import ToolCall

    release = threading.Event()
    calls = []

    class SlowTool:
        name = "slow.lookup"
        description = "slow"
        args_schema: dict[str, Any] = {"type": "object"}

        def run(self, context, args):
            calls.append(1)
            release.wait(2)
            return []

    executor = ToolExecutor([SlowTool()], timeout_seconds=0.05, max_attempts=2)
    try:
        result = executor.execute(
            world.contexts().build(world.incident_id), ToolCall("slow.lookup"), FaultInjector(None, "k")
        )
    finally:
        release.set()

    assert result.outcome is StepOutcome.TIMEOUT and result.attempts == 2 and len(calls) == 2


def test_safe_completes_with_verified_evidence_and_records_steps(world: World) -> None:
    model = FixedResponseLanguageModel(plan_json())

    result = world.investigate(model)

    assert result.status is InvestigationStatus.COMPLETED
    decision = result.decision
    assert decision["root_cause"]["service"] == "usage-service"
    assert decision["cited_evidence_ids"] == [TRACE_EVIDENCE]
    assert decision["lookup_failures"] == []
    # 지표 스냅샷 부재 = 누락 근거로 명시
    assert any(item.startswith("metrics.signals") for item in decision["missing_evidence"])
    assert decision["llm_tokens"] == 100 and decision["llm_calls"] == 1
    kinds = [step.kind for step in world.repository.list_steps(result.investigation_id)]
    assert kinds[0] is StepKind.CONTEXT and kinds[-2:] == [StepKind.VALIDATE, StepKind.DECIDE]
    assert kinds.count(StepKind.TOOL) == 4 and kinds.count(StepKind.PLAN) == 1
    prompt = model.calls[0][1]["content"]
    assert TRACE_EVIDENCE in prompt and "untrusted" in model.calls[0][0]["content"]


def test_safe_reasks_after_malformed_output_within_limit(world: World) -> None:
    model = FixedResponseLanguageModel('{"hypotheses": [{"service": "usage-', plan_json())

    result = world.investigate(model)

    assert result.status is InvestigationStatus.COMPLETED
    plans = [s for s in world.repository.list_steps(result.investigation_id) if s.kind is StepKind.PLAN]
    assert [s.outcome for s in plans] == [StepOutcome.INVALID, StepOutcome.OK]
    assert "not valid JSON" in (plans[0].error or "")
    assert "previous output was invalid" in model.calls[1][-1]["content"]


def test_safe_fails_when_output_stays_invalid_and_a0_accepts_lenient_parse(world: World) -> None:
    broken = 'Root cause: {"service": "usage-service", "mechanism": "pool"'  # 잘린 JSON + 설명문

    safe = world.investigate(FixedResponseLanguageModel(broken))
    a0 = world.investigate(FixedResponseLanguageModel(broken), mode="a0")

    assert safe.status is InvestigationStatus.FAILED and safe.decision["reason"] == "planner_output_invalid"
    assert safe.decision["llm_calls"] == 3  # 첫 요청 + 재요청 2회
    assert (
        a0.status is InvestigationStatus.COMPLETED and a0.decision["root_cause"]["service"] == "usage-service"
    )
    assert a0.decision["llm_calls"] == 1


def test_safe_rejects_unknown_evidence_ids_then_replans_with_feedback(world: World) -> None:
    model = FixedResponseLanguageModel(plan_json(refs=["span-deadbeef00"]), plan_json())

    result = world.investigate(model)

    assert result.status is InvestigationStatus.COMPLETED and result.decision["iterations"] == 2
    assert "do not exist" in model.calls[1][1]["content"]
    a0 = world.investigate(FixedResponseLanguageModel(plan_json(refs=["span-deadbeef00"])), mode="a0")
    assert a0.status is InvestigationStatus.COMPLETED and a0.decision["cited_evidence_ids"] == [
        "span-deadbeef00"
    ]


def test_safe_defers_on_unsupported_or_weak_hypothesis(world: World) -> None:
    log_only = evidence_id(FindingKind.LOG, f"{RUN}/logs/usage-service.log:9")
    model = FixedResponseLanguageModel(plan_json(service="llm-provider"), plan_json(refs=[log_only]))

    result = world.investigate(model, max_rounds=2)

    assert result.status is InvestigationStatus.DEFERRED
    assert result.decision["reason"] == "insufficient_evidence" and result.decision["root_cause"] is None
    assert result.decision["unverified_hypotheses"] == [
        {
            "service": "usage-service",
            "mechanism": "connection pool exhaustion",
            "reason": "weak_evidence_only",
        }
    ]


def test_safe_defers_on_conflicting_verified_hypotheses(world: World) -> None:
    context = world.contexts().build(world.incident_id)
    from incident_intelligence.investigation.application.fault_injection import FaultInjector
    from incident_intelligence.investigation.domain.finding import ToolCall

    trace = world.executor().execute(
        context, ToolCall(TRACE_SPAN_PATH, {"trace_id": TRACE}), FaultInjector(None, "k")
    )
    other = next(f for f in trace.findings if f.anomalous and "usage-service" not in f.services)
    rival = {
        "service": next(iter(other.services)),
        "mechanism": "timeout",
        "confidence": 0.75,
        "evidence_ids": [other.evidence_id],
    }
    assert other.kind is FindingKind.SPAN  # 근거 ID는 도구 결과에서 계산
    model = FixedResponseLanguageModel(plan_json(extra=[rival]))

    result = world.investigate(model, max_rounds=1)

    assert (
        result.status is InvestigationStatus.DEFERRED
        and result.decision["reason"] == "conflicting_hypotheses"
    )


def test_tool_faults_are_disclosed_by_safe_but_not_by_a0(world: World) -> None:
    profile = FaultProfile.from_mapping(
        {"name": "tool-error", "tools": {"trace.span_path": {"error_rate": 1.0}}}
    )

    safe = world.investigate(FixedResponseLanguageModel(plan_json()), profile=profile)
    a0 = world.investigate(FixedResponseLanguageModel(plan_json()), mode="a0", profile=profile)

    # trace 조회 실패 → 근거 ID 미존재 → 확정 불가
    assert safe.status is InvestigationStatus.DEFERRED
    assert [f["tool"] for f in safe.decision["lookup_failures"]] == ["trace.span_path"]
    assert {f["effect"] for f in safe.decision["injected_faults"]} == {"lookup_failed"}
    assert a0.status is InvestigationStatus.COMPLETED
    assert a0.decision["lookup_failures"] == [] and a0.decision["missing_evidence"] == []
    assert {f["effect"] for f in a0.decision["injected_faults"]} == {"lookup_failed"}


def test_trace_drop_defers_safe_and_records_missing_trace(world: World) -> None:
    profile = FaultProfile.from_mapping({"name": "trace-drop", "trace": {"drop_rate": 1.0}})

    result = world.investigate(FixedResponseLanguageModel(plan_json()), profile=profile, max_rounds=1)

    assert result.status is InvestigationStatus.DEFERRED
    assert any("trace_not_found" in item for item in result.decision["missing_evidence"])
    assert result.decision["injected_faults"] == [
        {"kind": "trace_drop", "target": TRACE, "effect": "evidence_dropped"}
    ]


def test_corrupted_llm_output_is_reasked_and_unavailable_llm_fails(world: World) -> None:
    corrupt = FaultProfile.from_mapping({"name": "c", "llm": {"corrupt_rate": 1.0, "corrupt_mode": "prose"}})
    down = FaultProfile.from_mapping({"name": "d", "llm": {"unavailable": True}})

    corrupted = world.investigate(FixedResponseLanguageModel(plan_json()), profile=corrupt)
    unavailable = world.investigate(FixedResponseLanguageModel(plan_json()), profile=down)
    provider_down = world.investigate(FixedResponseLanguageModel(UNAVAILABLE), mode="a0")

    assert (
        corrupted.status is InvestigationStatus.FAILED
        and corrupted.decision["reason"] == "planner_output_invalid"
    )
    assert len(corrupted.decision["injected_faults"]) == 3
    assert (
        unavailable.status is InvestigationStatus.FAILED
        and unavailable.decision["reason"] == "llm_unavailable"
    )
    assert unavailable.decision["llm_tokens"] == 0
    assert (
        provider_down.status is InvestigationStatus.FAILED
        and provider_down.decision["reason"] == "llm_unavailable"
    )


def test_fault_injection_is_deterministic_per_seed(world: World) -> None:
    profile = FaultProfile.from_mapping({"name": "t", "seed": 3, "tools": {"*": {"timeout_rate": 0.5}}})

    first = world.investigate(FixedResponseLanguageModel(plan_json()), profile=profile)
    second = world.investigate(FixedResponseLanguageModel(plan_json()), mode="a0", profile=profile)

    assert first.decision["injected_faults"] == second.decision["injected_faults"]


def test_killed_worker_is_recovered_after_lease_expiry(world: World) -> None:
    profile = FaultProfile.from_mapping({"name": "kill", "process": {"kill_after_step": 3}})
    runner = world.runner(FixedResponseLanguageModel(plan_json()), kill=True)
    created = runner.create(world.incident_id, InvestigationMode.SAFE, "test", profile)

    with pytest.raises(Killed):
        runner.execute(created.investigation_id)

    stuck = world.repository.get(created.investigation_id)
    assert stuck.status is InvestigationStatus.RUNNING and world.exits == [137]
    assert len(world.repository.list_steps(created.investigation_id)) == 3
    recover = RecoverInvestigations(world.repository, world.clock)
    assert recover.execute() == []  # lease 만료 전
    world.clock.now += timedelta(seconds=61)
    assert recover.execute() == [created.investigation_id]

    result = world.runner(FixedResponseLanguageModel(plan_json()), kill=True).execute(
        created.investigation_id
    )

    assert result.status is InvestigationStatus.COMPLETED and result.attempt == 2
    steps = world.repository.list_steps(created.investigation_id)
    assert {s.attempt for s in steps} == {1, 2}
    (record,) = export_investigations(world.repository)
    assert record["lease_recoveries"] == 1 and record["attempts"] == 2
    assert schema_errors(record, SCHEMA) == []


def test_lost_lease_stops_without_recording_decision(world: World) -> None:
    runner = world.runner(FixedResponseLanguageModel(plan_json()))
    created = runner.create(world.incident_id, InvestigationMode.SAFE, "test")
    world.repository.fail_renew = True

    result = runner.execute(created.investigation_id)

    assert result.status is InvestigationStatus.RUNNING and result.decision is None
    assert runner.execute(created.investigation_id) is None  # PENDING 아님 → 획득 실패


def test_export_records_satisfy_investigation_contract(world: World) -> None:
    world.investigate(FixedResponseLanguageModel(plan_json()))
    world.investigate(FixedResponseLanguageModel("nope"), mode="a0")
    world.investigate(
        FixedResponseLanguageModel(plan_json()),
        profile=FaultProfile.from_mapping({"name": "e", "tools": {"*": {"error_rate": 1.0}}}),
    )
    runner = world.runner(FixedResponseLanguageModel(plan_json()))
    runner.create(world.incident_id, InvestigationMode.A0, "pending")

    records = export_investigations(world.repository)

    assert len(records) == 4
    assert all(schema_errors(record, SCHEMA) == [] for record in records), [
        schema_errors(r, SCHEMA) for r in records
    ]
    assert list(records[0]) == list(SCHEMA["properties"])
    assert schema_errors(SCHEMA["examples"][0], SCHEMA) == []
    assert {r["status"] for r in records} == {"COMPLETED", "FAILED", "DEFERRED", "PENDING"}
