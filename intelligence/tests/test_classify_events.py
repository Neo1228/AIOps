import contextlib
from collections import Counter
from datetime import timedelta

import pytest
from factories import T0, TickingClock, ingest_fixture_runs, make_event, make_run
from in_memory_correlation import InMemoryIncidentRepository, InMemoryJudgmentRepository
from in_memory_evidence import InMemoryEvidenceRepository
from in_memory_ingestion import InMemoryEventRepository

from incident_intelligence.correlation.application.classify_events import (
    ClassifyEvents,
    EvidenceNotCollectedError,
    RunOrderError,
)
from incident_intelligence.correlation.domain.fingerprint import FingerprintMethod
from incident_intelligence.correlation.domain.incident import IncidentStatus
from incident_intelligence.correlation.domain.judgment import Decision
from incident_intelligence.evidence.domain.evidence import (
    EventEvidence,
    EvidenceKind,
    RootCauseCandidate,
    SpanStep,
    TraceLink,
)
from incident_intelligence.ingestion.domain.event import ErrorCategory

PHASE1_METHODS = [method for method in FingerprintMethod if not method.uses_evidence]


class Store:
    def __init__(self) -> None:
        self.events = InMemoryEventRepository()
        self.incidents = InMemoryIncidentRepository()
        self.judgments = InMemoryJudgmentRepository(self.events)
        self.evidence = InMemoryEvidenceRepository()

    def classify(self) -> ClassifyEvents:
        return ClassifyEvents(
            events=self.events,
            incidents=self.incidents,
            matcher=self.incidents,
            judgments=self.judgments,
            transaction=contextlib.nullcontext,
            clock=TickingClock(),
            timer=iter(range(0, 10_000)).__next__,
            evidence=self.evidence,
        )

    def add(self, run_id: str, offset_minutes: int, *events) -> None:
        self.events.save_run(make_run(run_id, offset_minutes))
        self.events.add_events(list(events))

    def decisions(self, method: FingerprintMethod) -> list[Decision]:
        return [judged.decision for judged in self.judgments.list_judged_events(method)]


def at(minutes: int, seconds: int = 0):
    return T0 + timedelta(minutes=minutes, seconds=seconds)


def test_first_event_creates_new_incident_and_same_fingerprint_attaches_within_run():
    store = Store()
    store.add(
        "r-1",
        0,
        make_event("r-1", "logs/a.log:1", "timeout duration_ms=1", observed_at=at(0, 1)),
        make_event("r-1", "logs/a.log:2", "timeout duration_ms=2", observed_at=at(0, 2)),
    )

    report = store.classify().execute(FingerprintMethod.A2)

    judged = store.judgments.list_judged_events(FingerprintMethod.A2)
    assert [j.decision for j in judged] == [Decision.NEW, Decision.ATTACHED]
    assert judged[0].incident_id == judged[1].incident_id
    assert report.incidents == 1
    assert report.decisions[Decision.NEW] == 1


def test_same_fingerprint_in_later_run_is_repeat_linked_to_resolved_past_incident():
    store = Store()
    store.add("r-1", 0, make_event("r-1", "logs/a.log:1", "timeout duration_ms=1", observed_at=at(0, 1)))
    store.add("r-2", 10, make_event("r-2", "logs/a.log:1", "timeout duration_ms=9", observed_at=at(10, 1)))

    store.classify().execute(FingerprintMethod.A2)

    first, second = store.judgments.list_judged_events(FingerprintMethod.A2)
    assert (first.decision, second.decision) == (Decision.NEW, Decision.REPEAT)
    assert second.repeat_of == first.incident_id
    assert second.incident_id != first.incident_id
    past = store.incidents.incidents[first.incident_id]
    assert past.status is IncidentStatus.RESOLVED
    assert past.resolved_at == make_run("r-1", 0).ended_at


def test_repeat_links_most_recent_resolved_incident_when_fingerprint_recurs_many_times():
    store = Store()
    for index in range(3):
        run_id = f"r-{index}"
        store.add(
            run_id, index * 10, make_event(run_id, "logs/a.log:1", "timeout", observed_at=at(index * 10, 1))
        )

    store.classify().execute(FingerprintMethod.A2)

    judged = store.judgments.list_judged_events(FingerprintMethod.A2)
    assert [j.decision for j in judged] == [Decision.NEW, Decision.REPEAT, Decision.REPEAT]
    assert judged[2].repeat_of == judged[1].incident_id


def test_policy_rejection_is_ignored_without_incident():
    store = Store()
    store.add(
        "r-1",
        0,
        make_event(
            "r-1", "load.jsonl:1", error_code="INVALID_MESSAGE", category=ErrorCategory.POLICY_REJECTION
        ),
    )

    report = store.classify().execute(FingerprintMethod.A2)

    (judged,) = store.judgments.list_judged_events(FingerprintMethod.A2)
    assert judged.decision is Decision.IGNORED
    assert judged.incident_id is None
    assert report.incidents == 0
    assert store.incidents.incidents == {}


def test_incidents_are_resolved_through_status_history_when_run_ends():
    store = Store()
    store.add("r-1", 0, make_event("r-1", "logs/a.log:1", "x"), make_event("r-1", "logs/b.log:1", "y"))

    store.classify().execute(FingerprintMethod.A2)

    assert all(i.status is IncidentStatus.RESOLVED for i in store.incidents.incidents.values())
    transitions = Counter((change.from_status, change.to_status) for change in store.incidents.history)
    assert transitions == {
        (None, IncidentStatus.DETECTED): 2,
        (IncidentStatus.DETECTED, IncidentStatus.RESOLVED): 2,
    }


def test_runs_are_processed_in_start_order_not_insertion_order():
    store = Store()
    store.add("r-late", 30, make_event("r-late", "logs/a.log:1", "timeout", observed_at=at(30, 1)))
    store.add("r-early", 0, make_event("r-early", "logs/a.log:1", "timeout", observed_at=at(0, 1)))

    report = store.classify().execute(FingerprintMethod.A2)

    assert report.runs == ["r-early", "r-late"]
    judged = {j.run_id: j.decision for j in store.judgments.list_judged_events(FingerprintMethod.A2)}
    assert judged == {"r-early": Decision.NEW, "r-late": Decision.REPEAT}


def test_second_execution_judges_only_new_runs():
    store = Store()
    store.add("r-1", 0, make_event("r-1", "logs/a.log:1", "timeout"))
    store.classify().execute(FingerprintMethod.A2)
    store.add("r-2", 10, make_event("r-2", "logs/a.log:1", "timeout", observed_at=at(10, 1)))

    report = store.classify().execute(FingerprintMethod.A2)

    assert report.runs == ["r-2"]
    assert store.decisions(FingerprintMethod.A2) == [Decision.NEW, Decision.REPEAT]


def test_execution_fails_when_unjudged_run_started_before_judged_run():
    store = Store()
    store.add("r-2", 10, make_event("r-2", "logs/a.log:1", "timeout", observed_at=at(10, 1)))
    store.classify().execute(FingerprintMethod.A2)
    store.add("r-1", 0, make_event("r-1", "logs/a.log:1", "timeout"))

    with pytest.raises(RunOrderError):
        store.classify().execute(FingerprintMethod.A2)


def test_reset_rejudges_all_runs_in_start_order():
    store = Store()
    store.add("r-2", 10, make_event("r-2", "logs/a.log:1", "timeout", observed_at=at(10, 1)))
    store.classify().execute(FingerprintMethod.A2)
    store.add("r-1", 0, make_event("r-1", "logs/a.log:1", "timeout"))
    use_case = store.classify()

    use_case.reset(FingerprintMethod.A2)
    use_case.execute(FingerprintMethod.A2)

    assert store.decisions(FingerprintMethod.A2) == [Decision.NEW, Decision.REPEAT]
    assert len(store.incidents.incidents) == 2


def test_methods_keep_separate_incidents_and_judgments():
    store = Store()
    store.add("r-1", 0, make_event("r-1", "logs/a.log:1", "timeout duration_ms=1"))
    store.add("r-2", 10, make_event("r-2", "logs/a.log:1", "timeout duration_ms=2", observed_at=at(10, 1)))

    store.classify().execute(FingerprintMethod.A1)
    store.classify().execute(FingerprintMethod.A2)

    assert store.decisions(FingerprintMethod.A1) == [Decision.NEW, Decision.NEW]
    assert store.decisions(FingerprintMethod.A2) == [Decision.NEW, Decision.REPEAT]


def test_processing_time_and_llm_tokens_are_recorded_per_event():
    store = Store()
    store.add("r-1", 0, make_event("r-1", "logs/a.log:1", "timeout"))

    store.classify().execute(FingerprintMethod.A2)

    (judged,) = store.judgments.list_judged_events(FingerprintMethod.A2)
    assert judged.processing_ms == 1000.0  # 가짜 타이머: 시작 0초, 종료 1초
    assert judged.llm_tokens == 0


def _ingest_fixture_runs() -> Store:
    store = Store()
    ingest_fixture_runs(store.events)
    return store


def test_fixture_runs_decisions_per_method():
    """r-fixture-b가 먼저 시작. A2는 엣지·부하 지문을 run 간 공유(REPEAT), A1은 부하 지문만 공유."""
    store = _ingest_fixture_runs()

    for method in PHASE1_METHODS:
        store.classify().execute(method)

    assert Counter(store.decisions(FingerprintMethod.A1)) == {
        Decision.NEW: 7,
        Decision.REPEAT: 1,
        Decision.ATTACHED: 2,
        Decision.IGNORED: 1,
    }
    assert Counter(store.decisions(FingerprintMethod.A2)) == {
        Decision.NEW: 4,
        Decision.REPEAT: 2,
        Decision.ATTACHED: 4,
        Decision.IGNORED: 1,
    }
    assert Counter(store.decisions(FingerprintMethod.A2_LOCATION)) == Counter(
        store.decisions(FingerprintMethod.A2)
    )


def _evidence(event, candidate: RootCauseCandidate | None, processing_ms: float = 2.0) -> EventEvidence:
    if candidate is None:
        return EventEvidence(
            event.event_id,
            event.run_id,
            EvidenceKind.NONE,
            None,
            T0,
            processing_ms,
            absence_reason="trace_not_found; no_metric_signal",
        )
    return EventEvidence(
        event.event_id,
        event.run_id,
        EvidenceKind.TRACE,
        candidate,
        T0,
        processing_ms,
        trace_id="0971d5eace0748ccf10549bde9f74173",
        trace_link=TraceLink.EVENT_TRACE_ID,
        span_path=(SpanStep("aa00000000000001", "chat-api", "POST", 10.0, True),),
    )


PROVIDER = RootCauseCandidate("llm-provider", "POST /v1/chat/completions", "timeout")
POOL = RootCauseCandidate("usage-service", "POST /v1/quota-reservations", "http_500")


def test_a7_separates_same_message_by_root_cause_and_repeats_only_same_cause():
    store = Store()
    first_provider = make_event("r-1", "logs/a.log:1", "timeout")
    first_pool = make_event("r-1", "logs/a.log:2", "timeout", observed_at=T0 + timedelta(seconds=1))
    second_pool = make_event("r-2", "logs/a.log:1", "timeout")
    store.add("r-1", 0, first_provider, first_pool)
    store.add("r-2", 10, second_pool)
    store.evidence.replace_run("r-1", [_evidence(first_provider, PROVIDER), _evidence(first_pool, POOL)])
    store.evidence.replace_run("r-2", [_evidence(second_pool, POOL)])

    store.classify().execute(FingerprintMethod.A2)
    report = store.classify().execute(FingerprintMethod.A7)

    assert store.decisions(FingerprintMethod.A2) == [Decision.NEW, Decision.ATTACHED, Decision.REPEAT]
    assert store.decisions(FingerprintMethod.A7) == [Decision.NEW, Decision.NEW, Decision.REPEAT]
    judged = store.judgments.list_judged_events(FingerprintMethod.A7)
    assert judged[0].fingerprint.endswith(" | root_cause=llm-provider POST /v1/chat/completions timeout")
    assert judged[2].repeat_of == judged[1].incident_id
    assert judged[2].evidence is not None and judged[2].evidence.candidate == POOL
    assert report.incidents == 3


def test_a7_defers_event_without_root_cause_evidence_and_ignores_policy_rejection():
    store = Store()
    unknown = make_event("r-1", "logs/a.log:1", "timeout")
    uncollected = make_event("r-1", "logs/a.log:3", "timeout", observed_at=T0 + timedelta(seconds=2))
    policy = make_event(
        "r-1",
        "load.jsonl:2",
        "http_response status=400",
        "INVALID_MESSAGE",
        ErrorCategory.POLICY_REJECTION,
        observed_at=T0 + timedelta(seconds=1),
    )
    store.add("r-1", 0, unknown, policy, uncollected)
    store.evidence.replace_run("r-1", [_evidence(unknown, None), _evidence(policy, None)])

    report = store.classify().execute(FingerprintMethod.A7)

    assert store.decisions(FingerprintMethod.A7) == [Decision.DEFERRED, Decision.IGNORED, Decision.DEFERRED]
    deferred = store.judgments.list_judged_events(FingerprintMethod.A7)
    assert deferred[0].incident_id is None
    assert deferred[0].fingerprint.endswith(" | root_cause=none")
    assert deferred[0].evidence.ref.reason == "trace_not_found; no_metric_signal"
    assert deferred[2].evidence.ref.reason == "evidence_not_collected"
    assert report.decisions[Decision.DEFERRED] == 2
    assert report.incidents == 0


def test_a7_processing_time_includes_evidence_collection_time():
    store = Store()
    event = make_event("r-1", "logs/a.log:1", "timeout")
    store.add("r-1", 0, event)
    store.evidence.replace_run("r-1", [_evidence(event, PROVIDER, processing_ms=2.5)])

    store.classify().execute(FingerprintMethod.A7)

    (judged,) = store.judgments.list_judged_events(FingerprintMethod.A7)
    assert judged.processing_ms == 1002.5


def test_a7_refuses_runs_without_collected_evidence():
    store = Store()
    store.add("r-1", 0, make_event("r-1", "logs/a.log:1", "timeout"))

    with pytest.raises(EvidenceNotCollectedError, match="collect-evidence"):
        store.classify().execute(FingerprintMethod.A7)

    assert store.decisions(FingerprintMethod.A7) == []
