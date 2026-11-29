"""감지·분류 자동화 (P7-01·P7-02): 감지 규칙(합성 시계열), 멱등 키·그룹 키, 실시간 근거, 사람 호출 정책, 감사 기록."""

import json
import math
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID

import pytest
from in_memory_alert_processing import InMemoryAlertRepository
from otlp_fixtures import document, pool_timeout_trace, provider_latency_trace, span

from incident_intelligence.alert_processing.application.analyze_group import AnalyzeGroup
from incident_intelligence.alert_processing.application.ingest_alerts import QueuedIngest
from incident_intelligence.alert_processing.application.work_queue import AlertWorker, WorkOutcome
from incident_intelligence.alert_processing.domain.alert import Alert, group_key
from incident_intelligence.correlation.domain.judgment import Decision
from incident_intelligence.evidence.adapters.otlp_trace_file import spans_of_document
from incident_intelligence.evidence.domain.evidence import EventEvidence, EvidenceKind, TraceLink
from incident_intelligence.evidence.domain.trace import Span
from incident_intelligence.ingestion.domain.event import ObservationRun
from incident_intelligence.monitoring.adapters.prometheus_http import parse_matrix, signal_queries
from incident_intelligence.monitoring.adapters.trace_tail import TraceFileTail
from incident_intelligence.monitoring.application.live_evidence import LiveEvidence
from incident_intelligence.monitoring.application.ports import Detection, TriageSnapshot
from incident_intelligence.monitoring.application.triage_incidents import TriageIncidents
from incident_intelligence.monitoring.application.watch import Watch, align
from incident_intelligence.monitoring.domain.alerting import anomaly_alert, family_of
from incident_intelligence.monitoring.domain.detection import (
    Anomaly,
    DetectionSettings,
    Detector,
    Sample,
    Signal,
    SignalFamily,
)
from incident_intelligence.monitoring.domain.fault_correlation import (
    AlertRef,
    JudgedAlert,
    TriageRecord,
    assemble,
    members_of,
)
from incident_intelligence.monitoring.domain.triage import (
    FAULT_ACTIONS,
    Action,
    AutomationDecision,
    Reason,
    Stage,
    incident_subject,
)
from incident_intelligence.monitoring.domain.window_evidence import (
    NO_WINDOW_TRACE,
    metric_candidate,
    window_finding,
)

T0 = datetime(2026, 11, 29, 10, 0, tzinfo=UTC)
STEP = timedelta(seconds=15)
SETTINGS = DetectionSettings(min_windows=2, clear_windows=2, baseline_windows=10, min_baseline=4)


def series(signal: Signal, values: Sequence[float], service: str = "usage-service", start: datetime = T0):
    return [
        Sample(signal, service, start + STEP * index, value, "usage-db") for index, value in enumerate(values)
    ]


def detect(signal: Signal, values: Sequence[float]) -> list[Anomaly]:
    return Detector(SETTINGS).observe_all(series(signal, values))


# --- 감지 규칙 (합성 시계열) ---


def test_sustained_shift_alerts_once_with_onset_at_first_breach():
    anomalies = detect(Signal.POOL_PENDING, [0, 0, 0, 0, 0, 3, 5, 6, 6, 6])
    assert len(anomalies) == 1
    anomaly = anomalies[0]
    assert anomaly.onset == T0 + STEP * 5
    assert anomaly.detected_at == T0 + STEP * 6
    assert (anomaly.value, anomaly.baseline, anomaly.threshold) == (5, 0, 1.0)
    assert anomaly.resource == "usage-db"


def test_single_spike_below_min_windows_is_not_alerted():
    assert detect(Signal.POOL_PENDING, [0, 0, 0, 0, 0, 4, 0, 0, 4, 0]) == []


def test_warmup_samples_are_not_judged():
    assert detect(Signal.POOL_PENDING, [5, 5, 5]) == []


def test_missing_sample_breaks_streak():
    assert detect(Signal.POOL_PENDING, [0, 0, 0, 0, 3, math.nan, 3, math.nan]) == []


def test_alert_rearms_only_after_clear_windows():
    values = [0, 0, 0, 0, 2, 2, 2, 0, 2, 2, 0, 0, 2, 2]
    anomalies = detect(Signal.POOL_PENDING, values)
    # 첫 발화(4·5), 정상 1개 후 재상승은 같은 이상 지속, 정상 2개 후 재상승(12·13)은 새 알림
    assert [anomaly.onset for anomaly in anomalies] == [T0 + STEP * 4, T0 + STEP * 12]


def test_latency_threshold_is_relative_to_baseline():
    # 기준 0.2 s: 하한 max(0.4, 0.7) = 0.7
    assert detect(Signal.LATENCY_P95, [0.2, 0.2, 0.2, 0.2, 0.6, 0.6, 0.6]) == []
    anomalies = detect(Signal.LATENCY_P95, [0.2, 0.2, 0.2, 0.2, 2.0, 2.0])
    assert len(anomalies) == 1
    assert anomalies[0].threshold == pytest.approx(0.7)


def test_saturated_error_ratio_baseline_cannot_alert():
    """기준 오류율 100%(상시 실패 의존성)에서는 증가 여지 없음 → 오탐 0."""
    assert detect(Signal.ERROR_RATIO, [1.0] * 12) == []
    assert len(detect(Signal.ERROR_RATIO, [0.0, 0.0, 0.0, 0.0, 0.5, 0.5])) == 1


def test_breaching_samples_do_not_enter_baseline():
    detector = Detector(SETTINGS)
    detector.observe_all(series(Signal.TIMEOUT, [0, 0, 0, 0] + [5] * 30))
    # 이상 지속 중 기준 0 유지: 정상 2개 후 다시 5 → 새 알림 (기준이 5로 오염되면 미감지)
    after = detector.observe_all(series(Signal.TIMEOUT, [0, 0, 5, 5], start=T0 + STEP * 34))
    assert len(after) == 1
    assert after[0].baseline == 0


def test_replayed_samples_are_ignored():
    detector = Detector(SETTINGS)
    samples = series(Signal.POOL_PENDING, [0, 0, 0, 0, 3, 3])
    assert len(detector.observe_all(samples)) == 1
    assert detector.observe_all(samples) == []


# --- 멱등 키·그룹 키 ---


def anomaly_of(signal: Signal, service: str = "usage-service", onset: datetime = T0) -> Anomaly:
    return Anomaly(signal, service, onset, onset + STEP, 3.0, 0.0, 1.0, "usage-db")


def test_alert_key_and_event_id_are_deterministic():
    first = anomaly_alert(anomaly_of(Signal.POOL_PENDING), "watch-a", T0)
    again = anomaly_alert(anomaly_of(Signal.POOL_PENDING), "watch-b", T0 + STEP)
    assert first.alert_key == again.alert_key == f"POOL_PENDING:usage-service@{T0.isoformat()}"
    assert first.event.event_id == again.event.event_id
    assert family_of(first.event) is SignalFamily.SATURATION


def test_group_key_is_family_service_and_window():
    pending = anomaly_alert(anomaly_of(Signal.POOL_PENDING), "w", T0)
    timeouts = anomaly_alert(anomaly_of(Signal.POOL_TIMEOUT, onset=T0 + STEP), "w", T0)
    latency = anomaly_alert(anomaly_of(Signal.LATENCY_P95), "w", T0)
    other = anomaly_alert(anomaly_of(Signal.POOL_PENDING, service="chat-api"), "w", T0)
    assert group_key(pending) == group_key(timeouts)
    assert len({group_key(pending), group_key(latency), group_key(other)}) == 3


@dataclass
class FakeMetrics:
    values: dict[Signal, list[float]]
    fail: bool = False

    def samples(self, signal: Signal, start: datetime, end: datetime, step: timedelta) -> list[Sample]:
        if self.fail:
            raise ConnectionError("prometheus down")
        result = []
        for index, value in enumerate(self.values.get(signal, [])):
            at = T0 + STEP * index
            if start <= at <= end:
                result.append(Sample(signal, "usage-service", at, value, "usage-db"))
        return result


@dataclass
class InMemoryMonitoring:
    alerts: InMemoryAlertRepository
    runs: list[ObservationRun] = field(default_factory=list)
    decisions: list[AutomationDecision] = field(default_factory=list)
    evidences: dict[UUID, EventEvidence] = field(default_factory=dict)
    detection_details: dict[UUID, Detection] = field(default_factory=dict)

    @contextmanager
    def transaction(self) -> Iterator[None]:
        yield

    def save_run(self, run: ObservationRun) -> None:
        self.runs.append(run)

    def add_decision(self, decision: AutomationDecision) -> bool:
        if any((d.stage, d.subject) == (decision.stage, decision.subject) for d in self.decisions):
            return False
        self.decisions.append(decision)
        return True

    def record_detection(self, alert: Alert, decision: AutomationDecision) -> bool:
        detail = decision.detail
        self.detection_details[alert.event.event_id] = Detection(
            alert.event,
            Signal(detail["signal"]),
            detail["resource"],
            detail["value"],
            detail["series"],
            detail.get("threshold"),
        )
        return self.add_decision(decision)

    def list_events(self, event_ids: Sequence[UUID]) -> dict[UUID, EventEvidence]:
        return {event_id: self.evidences[event_id] for event_id in event_ids if event_id in self.evidences}

    def add(self, evidences: Sequence[EventEvidence]) -> None:
        for evidence in evidences:
            self.evidences.setdefault(evidence.event_id, evidence)

    def detections(self, event_ids: Sequence[UUID]) -> dict[UUID, Detection]:
        return {i: self.detection_details[i] for i in event_ids if i in self.detection_details}

    def triage_snapshot(self, since: datetime) -> TriageSnapshot:
        detect = {d.subject: d.detail for d in self.decisions if d.stage is Stage.DETECT}
        rows = []
        for judgment in self.alerts.judgments.values():
            if judgment.decision is Decision.IGNORED:
                continue
            stored = self.alerts.alerts[judgment.alert_key]
            event = stored.alert.event
            detail = detect.get(judgment.alert_key, {})
            incident = self.alerts.incidents.get(judgment.incident_id) if judgment.incident_id else None
            evidence = self.evidences.get(event.event_id)
            rows.append(
                JudgedAlert(
                    alert=AlertRef(
                        judgment.alert_key,
                        detail.get("signal", event.error_code or ""),
                        detail.get("service", event.service),
                        event.observed_at,
                        detail.get("threshold"),
                        judgment.root_cause,
                    ),
                    group_key=stored.group_key,
                    judged_at=judgment.judged_at,
                    incident_id=judgment.incident_id,
                    incident_detected_at=incident.detected_at if incident else None,
                    path_services=frozenset(s.service for s in evidence.span_path)
                    if evidence
                    else frozenset(),
                )
            )
        records = [
            TriageRecord(d.subject, d.action.value, d.reason, d.incident_id, d.correlated_to)
            for d in self.decisions
            if d.stage is Stage.TRIAGE
        ]
        pending, faults = assemble(members_of(rows), records)
        return TriageSnapshot(pending, faults)

    def first_incident_with_signature(self, signature: str) -> UUID | None:
        return next(
            (
                d.incident_id
                for d in self.decisions
                if d.stage is Stage.TRIAGE and d.signature == signature and d.action in FAULT_ACTIONS
            ),
            None,
        )


def make_watch(metrics: FakeMetrics, monitoring: InMemoryMonitoring, now: datetime) -> Watch:
    return Watch(
        metrics,
        monitoring,
        QueuedIngest(monitoring.alerts, backlog_limit=None, clock=lambda: now),
        ObservationRun("watch-test", T0, None),
        STEP,
        timedelta(minutes=5),
        Detector(SETTINGS),
        signals=[Signal.POOL_PENDING],
        clock=lambda: now,
    )


def test_watch_emits_alert_audit_and_queue_once_even_after_restart():
    monitoring = InMemoryMonitoring(InMemoryAlertRepository())
    metrics = FakeMetrics({Signal.POOL_PENDING: [0, 0, 0, 0, 0, 4, 4, 4]})
    now = T0 + STEP * 7
    first = make_watch(metrics, monitoring, now)
    assert len(first.tick()) == 1
    assert first.tick() == []  # 같은 구간 재조회 없음
    restarted = make_watch(metrics, monitoring, now)  # 새 프로세스: 기준 재학습 후 같은 onset 재감지
    assert len(restarted.tick()) == 1
    assert dict(first.stats.outcomes) == {"ACCEPTED": 1}
    assert dict(restarted.stats.outcomes) == {"DUPLICATE": 1}
    assert len(monitoring.alerts.alerts) == 1
    detect_rows = [d for d in monitoring.decisions if d.stage is Stage.DETECT]
    assert [(d.action, d.reason) for d in detect_rows] == [(Action.ALERT, "POOL_PENDING")]
    assert detect_rows[0].detail["onset"] == (T0 + STEP * 5).isoformat()


def test_watch_query_failure_keeps_window_for_retry():
    monitoring = InMemoryMonitoring(InMemoryAlertRepository())
    metrics = FakeMetrics({Signal.POOL_PENDING: [0, 0, 0, 0, 0, 4, 4]}, fail=True)
    watch = make_watch(metrics, monitoring, T0 + STEP * 6)
    with pytest.raises(ConnectionError):
        watch.tick()
    metrics.fail = False
    assert len(watch.tick()) == 1
    assert watch.stats.failures == 1


def test_align_floors_to_step():
    assert align(T0 + timedelta(seconds=29), STEP) == T0 + STEP


# --- 실시간 근거 ---


def spans_of(documents: list[dict]) -> list[Span]:
    return [s for item in documents for s in spans_of_document(item)]


def test_window_finding_picks_majority_root_cause():
    traces = [spans_of(pool_timeout_trace(f"{i:032x}", T0 + timedelta(seconds=i), f"b{i}")) for i in range(3)]
    traces.append(spans_of(provider_latency_trace("f" * 32, T0, "aa")))
    found = window_finding(SignalFamily.SATURATION, "usage-service", traces)
    assert found is not None
    assert found.support == 3
    assert found.trace_id == f"{0:032x}"
    assert found.finding.candidate.service == "usage-service"


def test_window_finding_latency_uses_slowest_related_traces():
    traces = [spans_of(provider_latency_trace("a" * 32, T0, "aa"))]
    found = window_finding(SignalFamily.LATENCY, "chat-api", traces)
    assert found is not None
    assert window_finding(SignalFamily.LATENCY, "tool-runtime", traces) is None


def test_window_finding_ignores_errors_unrelated_to_anomalous_service():
    def make(span_id: str, parent: str | None, service: str, error: bool, peer: str | None = None) -> Span:
        attributes = {"server.address": peer} if peer else {}
        start = int(T0.timestamp() * 1e9)
        kind = 3 if peer else 2
        return Span(
            "a" * 32,
            span_id,
            parent,
            service,
            "op",
            kind,
            start,
            start + 10**9,
            2 if error else 0,
            "",
            attributes,
        )

    # 사용량 서비스 호출은 정상, 외부 제공자 호출만 오류 → 사용량 서비스 이상 근거 아님
    trace = [
        make("1", None, "chat-api", True),
        make("2", "1", "agent-orchestrator", False, peer="usage-service"),
        make("3", "1", "agent-orchestrator", True, peer="llm-gateway"),
    ]
    assert window_finding(SignalFamily.SATURATION, "usage-service", [trace]) is None
    assert window_finding(SignalFamily.ERRORS, "llm-gateway", [trace]) is not None


def test_metric_candidate_only_for_saturation_with_resource():
    candidate = metric_candidate(Signal.POOL_TIMEOUT, "usage-service", "usage-db")
    assert (
        candidate is not None and candidate.key == "usage-service db.client.connection pool=usage-db timeout"
    )
    assert metric_candidate(Signal.LATENCY_P95, "chat-api", None) is None
    assert metric_candidate(Signal.POOL_PENDING, "usage-service", None) is None


@dataclass
class FixedTraces:
    traces: list[list[Span]] | None

    def traces_between(self, start: datetime, end: datetime) -> list[list[Span]] | None:
        return self.traces


def detection(signal: Signal, service: str, resource: str | None = "usage-db") -> Detection:
    alert = anomaly_alert(anomaly_of(signal, service), "watch-test", T0)
    return Detection(alert.event, signal, resource, 3.0, "query")


@pytest.mark.parametrize(
    ("traces", "signal", "kind", "reason"),
    [
        ("pool", Signal.POOL_PENDING, EvidenceKind.TRACE, None),
        ([], Signal.POOL_PENDING, EvidenceKind.METRIC, None),
        ([], Signal.LATENCY_P95, EvidenceKind.NONE, NO_WINDOW_TRACE),
        (None, Signal.LATENCY_P95, EvidenceKind.NONE, "trace_file_absent"),
    ],
)
def test_live_evidence_kinds(traces, signal, kind, reason):
    if traces == "pool":
        traces = [spans_of(pool_timeout_trace("c" * 32, T0, "cc"))]
    monitoring = InMemoryMonitoring(InMemoryAlertRepository())
    evidence = LiveEvidence(monitoring, FixedTraces(traces), clock=lambda: T0 + STEP)
    item = detection(signal, "usage-service")
    monitoring.detection_details[item.event.event_id] = item
    collected = evidence.list_events([item.event.event_id])[item.event.event_id]
    assert collected.kind is kind
    assert collected.absence_reason == reason
    assert [ref.kind for ref in collected.metric_signals] == [signal.value]
    if kind is EvidenceKind.TRACE:
        assert collected.trace_link is TraceLink.ANOMALY_WINDOW
    # 저장 후 재조회 = 저장된 근거 (재계산 없음)
    assert evidence.list_events([item.event.event_id])[item.event.event_id] is collected


# --- 자동 분석 연결 + 사람 호출 정책 ---


def run_pipeline(
    monitoring: InMemoryMonitoring, traces: list[list[Span]], values: list[float], start: datetime
):
    metrics = FakeMetrics({Signal.POOL_PENDING: values})
    now = start
    watch = make_watch(metrics, monitoring, now)
    watch.tick()
    worker = AlertWorker(
        monitoring.alerts,
        AnalyzeGroup(
            monitoring.alerts,
            LiveEvidence(monitoring, FixedTraces(traces), clock=lambda: now),
            clock=lambda: now + timedelta(seconds=1),
        ),
        "w1",
        clock=lambda: now + timedelta(seconds=1),
    )
    while worker.run_once() is not WorkOutcome.IDLE:
        pass


def test_new_root_cause_pages_and_repeat_auto_closes_with_audit():
    monitoring = InMemoryMonitoring(InMemoryAlertRepository())
    pages: list[AutomationDecision] = []
    triage = TriageIncidents(monitoring, pages.append, clock=lambda: T0 + timedelta(hours=1))
    pool = [spans_of(pool_timeout_trace("d" * 32, T0, "dd"))]

    run_pipeline(monitoring, pool, [0, 0, 0, 0, 0, 4, 4, 4], T0 + STEP * 7)
    first = triage.run()
    assert [(d.action, d.reason) for d in first] == [(Action.PAGE, Reason.NEW_SIGNATURE.value)]
    assert pages == first
    assert triage.run() == []  # 같은 Incident 재결정 없음

    # 같은 원인, 다른 시간 창(새 그룹) → 반복 원인 자동 종료, 호출 없음
    values = [0] * 40 + [0, 0, 0, 0, 0, 4, 4, 4]
    run_pipeline(monitoring, pool, values, T0 + STEP * 47)
    second = triage.run()
    assert [(d.action, d.reason) for d in second] == [(Action.AUTO_CLOSE, Reason.REPEAT_SIGNATURE.value)]
    assert second[0].repeat_of == first[0].incident_id
    assert second[0].signature == first[0].signature
    assert len(pages) == 1
    assert second[0].subject == incident_subject(second[0].incident_id)


def test_deferred_group_pages_once():
    monitoring = InMemoryMonitoring(InMemoryAlertRepository())
    metrics = FakeMetrics({Signal.LATENCY_P95: [0.1, 0.1, 0.1, 0.1, 0.1, 3.0, 3.0, 3.0]})
    now = T0 + STEP * 7
    watch = make_watch(metrics, monitoring, now)
    watch._signals = (Signal.LATENCY_P95,)
    watch.tick()
    worker = AlertWorker(
        monitoring.alerts,
        AnalyzeGroup(
            monitoring.alerts,
            LiveEvidence(monitoring, FixedTraces([]), clock=lambda: now),
            clock=lambda: now + timedelta(seconds=1),
        ),
        "w1",
        clock=lambda: now + timedelta(seconds=1),
    )
    assert worker.run_once() is WorkOutcome.DONE
    pages: list[AutomationDecision] = []
    decisions = TriageIncidents(monitoring, pages.append).run()
    assert [(d.action, d.reason) for d in decisions] == [(Action.PAGE, Reason.DEFERRED.value)]
    assert decisions[0].subject.startswith("deferred:")
    assert TriageIncidents(monitoring, pages.append).run() == []
    assert len(pages) == 1


def test_automation_decision_invariants():
    with pytest.raises(ValueError):
        AutomationDecision(Stage.TRIAGE, "s", Action.ALERT, "r", "a", T0)
    with pytest.raises(ValueError):
        AutomationDecision(Stage.TRIAGE, "s", Action.AUTO_CLOSE, "r", "a", T0)


# --- 어댑터 ---


def test_parse_matrix_keeps_max_resource_and_nan():
    document_ = {
        "status": "success",
        "data": {
            "result": [
                {
                    "metric": {"job": "usage-service", "pool": "a"},
                    "values": [[1795000000, "1"], [1795000015, "NaN"]],
                },
                {"metric": {"job": "usage-service", "pool": "b"}, "values": [[1795000000, "3"]]},
                {"metric": {"instance": "x"}, "values": [[1795000000, "9"]]},
            ]
        },
    }
    parsed = parse_matrix(document_)
    at = datetime.fromtimestamp(1795000000, UTC)
    assert parsed[("usage-service", at)] == (3.0, "b")
    assert math.isnan(parsed[("usage-service", at + STEP)][0])
    assert len(parsed) == 2


def test_signal_queries_cover_every_signal_without_service_names():
    queries = signal_queries(60)
    assert set(queries) == set(Signal)
    text = " ".join(q for group in queries.values() for q in group)
    assert "[60s]" in text and "chat-api" not in text and "usage-service" not in text


def test_trace_tail_reads_increments_partial_lines_and_rotation(tmp_path: Path):
    path = tmp_path / "traces.jsonl"
    edge = span("e" * 32, "e1", None, "POST /v1/x", 2, T0, 100)
    later = span("f" * 32, "f1", None, "POST /v1/x", 2, T0 + timedelta(seconds=5), 100)
    path.write_text(
        json.dumps(document("chat-api", edge)) + "\n" + json.dumps(document("chat-api", later))[:20]
    )
    tail = TraceFileTail(path, clock=lambda: T0)
    window = (T0 - STEP, T0 + STEP)
    assert [spans[0].trace_id for spans in tail.traces_between(*window)] == ["e" * 32]
    path.rename(tmp_path / "traces-rotated.jsonl")  # 회전: Collector가 기존 파일 이름 변경 후 새 파일 생성
    path.write_text(json.dumps(document("chat-api", later)) + "\n")
    assert [spans[0].trace_id for spans in tail.traces_between(*window)] == ["e" * 32, "f" * 32]
    assert TraceFileTail(tmp_path / "absent.jsonl").traces_between(*window) is None


def test_watch_ignores_history_anomalies_older_than_startup_grace():
    monitoring = InMemoryMonitoring(InMemoryAlertRepository())
    metrics = FakeMetrics({Signal.POOL_PENDING: [0, 0, 0, 0, 0, 4, 4] + [0] * 13})
    now = T0 + STEP * 19  # onset(T0 + 5 step)이 기동 grace(2분) 이전
    watch = make_watch(metrics, monitoring, now)
    assert watch.tick() == []
    assert monitoring.alerts.alerts == [] or len(monitoring.alerts.alerts) == 0
