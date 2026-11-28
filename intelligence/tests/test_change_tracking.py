"""변경 추적 (P3-01·P3-03·P3-04): 변경 기록 읽기·같은 변경 판정·수집, Incident별 후보 변경 순위와 내보내기 계약."""

import contextlib
import io
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import pytest
from in_memory_change_tracking import InMemoryChangeRepository
from in_memory_evidence import InMemoryEvidenceRepository
from test_judgment_export_contract import schema_errors

from incident_intelligence import cli
from incident_intelligence.change_tracking.adapters.run_change_log import RunChangeLogReader
from incident_intelligence.change_tracking.adapters.ssm_parameter_history import SsmParameterHistoryReader
from incident_intelligence.change_tracking.application.collect_changes import CollectChanges
from incident_intelligence.change_tracking.application.rank_changes import (
    EXPORT_FIELDS,
    RankChanges,
    export_record,
)
from incident_intelligence.change_tracking.domain.change import (
    ChangeEvent,
    ChangeKind,
    ChangeSource,
    target_service_of,
)
from incident_intelligence.change_tracking.domain.ranking import (
    ChangeRankingMethod,
    EvidenceMatch,
    IncidentContext,
    rank_changes,
    signal_terms,
    terms,
)
from incident_intelligence.correlation.application.ports import JudgedEvent
from incident_intelligence.correlation.domain.fingerprint import FingerprintMethod
from incident_intelligence.correlation.domain.judgment import Decision, EvidenceRef, JudgmentEvidence
from incident_intelligence.evidence.domain.evidence import (
    EventEvidence,
    EvidenceKind,
    MetricSignalRef,
    RootCauseCandidate,
    SpanStep,
    TraceLink,
)
from incident_intelligence.ingestion.domain.event import ErrorCategory

CONTRACTS = Path(__file__).resolve().parents[2] / "contracts/events"
CHANGE_SCHEMA = json.loads((CONTRACTS / "configuration-change.v1.schema.json").read_text(encoding="utf-8"))
RANKING_SCHEMA = json.loads((CONTRACTS / "change-ranking-export.v1.schema.json").read_text(encoding="utf-8"))
T0 = datetime(2026, 11, 29, 3, 0, tzinfo=UTC)
POOL = "/aiops/target/usage-service/db-max-pool-size"
LLM_TIMEOUT = "/aiops/target/llm-gateway/llm-provider-read-timeout"
ORCHESTRATOR_TIMEOUT = "/aiops/target/agent-orchestrator/tool-runtime-read-timeout"
QUOTA_TIMEOUT = RootCauseCandidate("usage-service", "POST /v1/quota-reservations", "timeout")
RESERVATION_TTL = "/aiops/target/usage-service/reservation-ttl"
POOL_PENDING = MetricSignalRef(
    "POOL_SATURATION",
    "usage-service",
    "metrics/b8-usage-service.prom.gz",
    'hikaricp_connections_pending{application="usage-service",pool="usage-db"}',
    3.0,
)
QUOTA_SERVER_ERROR = MetricSignalRef(
    "SERVER_ERROR",
    "usage-service",
    "metrics/b8-usage-service.prom.gz",
    'http_server_request_duration_seconds_count{http_route="/v1/quota-reservations",status="500"}',
    2.0,
)


def change(
    key: str,
    at: datetime,
    version: int | None = 1,
    new_value: str = "2",
    source: ChangeSource = ChangeSource.RUN_CHANGE_LOG,
) -> ChangeEvent:
    return ChangeEvent(
        change_id=uuid4(),
        kind=ChangeKind.SSM_PARAMETER,
        target_service=target_service_of(key) or "unknown",
        key=key,
        previous_value="10",
        new_value=new_value,
        version=version,
        changed_at=at,
        actor="experiment-runner",
        source=source,
        source_ref="r-1/changes.jsonl:1",
    )


def context(
    root_cause: RootCauseCandidate | None = QUOTA_TIMEOUT, path=("chat-api", "agent-orchestrator"), signals=()
):
    return IncidentContext(uuid4(), "r-1", T0, root_cause, frozenset(path), signal_terms(signals))


# --- 같은 변경 판정 ---


def test_same_change_requires_same_version_within_tolerance_or_same_value_when_unversioned() -> None:
    runner = change(POOL, T0, version=26)

    assert runner.is_same_change(
        change(POOL, T0 + timedelta(seconds=0.4), 26, source=ChangeSource.SSM_PARAMETER_HISTORY)
    )
    assert not runner.is_same_change(change(POOL, T0, 27))
    assert not runner.is_same_change(
        change(POOL, T0 + timedelta(hours=2), 26)
    )  # 에뮬레이터 재생성 후 버전 재사용
    assert not runner.is_same_change(change(LLM_TIMEOUT, T0, 26))
    assert runner.is_same_change(change(POOL, T0 + timedelta(seconds=0.5), None))
    assert not runner.is_same_change(change(POOL, T0 + timedelta(seconds=0.5), None, new_value="3"))


def test_target_service_follows_parameter_path_rule() -> None:
    assert target_service_of(POOL) == "usage-service"
    assert target_service_of("/other/usage-service/x") is None


# --- 출처 읽기 ---


def test_run_change_log_reader_reads_contract_lines_and_reports_absent_file(tmp_path: Path) -> None:
    (tmp_path / "r-1").mkdir()
    (tmp_path / "r-old").mkdir()
    lines = [json.dumps(example) for example in CHANGE_SCHEMA["examples"]]
    (tmp_path / "r-1" / "changes.jsonl").write_text("\n".join(lines) + "\n\n")

    changes = RunChangeLogReader(tmp_path).read_changes("r-1")

    assert changes is not None and [c.key for c in changes] == [e["key"] for e in CHANGE_SCHEMA["examples"]]
    assert changes[0].version == 26 and changes[0].previous_value == "10" and changes[1].actor is None
    assert changes[0].source is ChangeSource.RUN_CHANGE_LOG and changes[1].source_ref == "r-1/changes.jsonl:2"
    assert RunChangeLogReader(tmp_path).read_changes("r-old") is None
    with pytest.raises(FileNotFoundError):
        RunChangeLogReader(tmp_path).read_changes("r-missing")


def test_run_change_log_reader_rejects_malformed_line_with_location(tmp_path: Path) -> None:
    (tmp_path / "r-1").mkdir()
    (tmp_path / "r-1" / "changes.jsonl").write_text('{"key": "x"}\n')

    with pytest.raises(ValueError, match=r"r-1/changes.jsonl:1: .*누락"):
        RunChangeLogReader(tmp_path).read_changes("r-1")


class FakeSsm:
    """SSM AWS JSON 1.1 응답 대역 (urllib opener 자리). 페이지 크기 2로 NextToken 경로 확인."""

    def __init__(self, history: dict[str, list[tuple[int, str, float]]]) -> None:
        self.history = history
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def __call__(self, request, timeout: float):
        action = request.headers["X-amz-target"].removeprefix("AmazonSSM.")
        body = json.loads(request.data)
        self.calls.append((action, body))
        if action == "GetParametersByPath":
            items = [{"Name": name} for name in sorted(self.history)]
        else:
            items = [
                {"Name": body["Name"], "Version": v, "Value": value, "Type": "String", "LastModifiedDate": at}
                for v, value, at in self.history[body["Name"]]
            ]
        start = int(body.get("NextToken", 0))
        page: dict[str, Any] = {"Parameters": items[start : start + 2]}
        if start + 2 < len(items):
            page["NextToken"] = str(start + 2)
        return contextlib.nullcontext(io.BytesIO(json.dumps(page).encode()))


def test_ssm_history_reader_paginates_and_derives_previous_values() -> None:
    epoch = T0.timestamp()
    ssm = FakeSsm(
        {
            POOL: [(23, "10", epoch), (21, "10", epoch - 20), (22, "16", epoch - 10)],
            LLM_TIMEOUT: [(1, "10s", epoch - 100)],
            "/other/path": [(1, "x", epoch)],
        }
    )

    changes = SsmParameterHistoryReader("http://ssm.test", opener=ssm).read_changes()

    pool = [(c.version, c.previous_value, c.new_value) for c in changes if c.key == POOL]
    assert pool == [(21, None, "10"), (22, "10", "16"), (23, "16", "10")]
    assert {c.target_service for c in changes} == {"usage-service", "llm-gateway"}
    assert all(c.source is ChangeSource.SSM_PARAMETER_HISTORY and c.actor is None for c in changes)
    assert changes[-1].changed_at == T0
    assert (
        "GetParametersByPath",
        {"Path": "/aiops/target/", "Recursive": True, "NextToken": "2"},
    ) in ssm.calls
    assert {action for action, _ in ssm.calls} == {"GetParametersByPath", "GetParameterHistory"}


def test_ssm_history_reader_raises_connection_error_when_endpoint_unreachable() -> None:
    def refuse(request, timeout):
        raise OSError("refused")

    with pytest.raises(ConnectionError, match="GetParametersByPath"):
        SsmParameterHistoryReader("http://ssm.test", opener=refuse).read_changes()


# --- 수집 ---


def test_collect_changes_stores_same_change_from_both_sources_once_and_is_idempotent() -> None:
    repository = InMemoryChangeRepository()
    use_case = CollectChanges(repository, contextlib.nullcontext)
    runner = [change(POOL, T0, 26), change(POOL, T0 + timedelta(seconds=90), 27, new_value="10")]
    history = [
        change(POOL, T0 + timedelta(seconds=0.3), 26, source=ChangeSource.SSM_PARAMETER_HISTORY),
        change(POOL, T0 + timedelta(seconds=90.2), 27, "10", ChangeSource.SSM_PARAMETER_HISTORY),
        change(POOL, T0 - timedelta(minutes=5), 25, "10", ChangeSource.SSM_PARAMETER_HISTORY),
    ]

    first = use_case.execute(runner)
    second = use_case.execute(history)
    again = use_case.execute(runner + history)

    assert (first.read, first.inserted, first.duplicates) == (2, 2, 0)
    assert (second.inserted, second.duplicates) == (1, 2)
    assert (again.inserted, again.duplicates) == (0, 5)
    assert [c.version for c in repository.list_key(ChangeKind.SSM_PARAMETER, POOL)] == [25, 26, 27]


# --- 순위 ---


def test_rank_b0_orders_by_proximity_and_b1_puts_root_cause_service_first() -> None:
    cause = change(POOL, T0 - timedelta(seconds=4), 26)
    decoys = [
        change(LLM_TIMEOUT, T0 - timedelta(seconds=3.5), 2),
        change(ORCHESTRATOR_TIMEOUT, T0 - timedelta(seconds=3), 2),
    ]
    late = change(LLM_TIMEOUT, T0 + timedelta(seconds=1), 3)  # Incident 시작 뒤 → 후보 아님
    old = change(POOL, T0 - timedelta(seconds=400), 25)  # 후보 구간 밖
    window = timedelta(seconds=300)

    b0 = rank_changes(context(), [cause, *decoys, late, old], ChangeRankingMethod.B0, window)
    b1 = rank_changes(context(), [cause, *decoys, late, old], ChangeRankingMethod.B1, window)

    assert [r.change.key for r in b0] == [ORCHESTRATOR_TIMEOUT, LLM_TIMEOUT, POOL]
    assert [r.change.key for r in b1] == [POOL, ORCHESTRATOR_TIMEOUT, LLM_TIMEOUT]
    assert [r.match for r in b1] == [
        EvidenceMatch.ROOT_CAUSE_SERVICE,
        EvidenceMatch.TRACE_PATH_SERVICE,
        EvidenceMatch.NONE,
    ]
    assert [r.rank for r in b1] == [1, 2, 3] and b1[0].lead_seconds == 4.0


def test_rank_b1_breaks_ties_within_tier_by_proximity_and_falls_back_without_root_cause() -> None:
    previous_restore = change(POOL, T0 - timedelta(seconds=150), 25, new_value="10")
    cause = change(POOL, T0 - timedelta(seconds=4), 26)
    decoy = change(LLM_TIMEOUT, T0 - timedelta(seconds=1), 2)
    window = timedelta(seconds=300)

    ranked = rank_changes(context(), [previous_restore, decoy, cause], ChangeRankingMethod.B1, window)
    unknown = rank_changes(
        context(None, ()), [previous_restore, decoy, cause], ChangeRankingMethod.B1, window
    )

    assert [r.change.version for r in ranked] == [26, 25, 2]
    assert [r.change.version for r in unknown] == [2, 26, 25]  # 근거 없음 → 시간 근접과 같은 순서
    assert rank_changes(context(), [cause], ChangeRankingMethod.B1, timedelta(seconds=3)) == []


def test_terms_split_lowercase_words_drop_short_numeric_and_plural_s() -> None:
    assert terms("db-max-pool-size") == {"max", "pool", "size"}
    assert terms("hikaricp_connections_pending") == {"hikaricp", "connection", "pending"}
    assert terms("POOL_SATURATION v1 access") == {"pool", "saturation", "access"}


def test_signal_terms_use_signal_kind_and_metric_name_without_labels() -> None:
    by_service = signal_terms([POOL_PENDING, QUOTA_SERVER_ERROR])

    assert by_service["usage-service"] >= {"pool", "saturation", "hikaricp", "pending", "server", "error"}
    assert not by_service["usage-service"] & {"quota", "reservation", "usage", "db"}  # 라벨 값 제외


def test_rank_b1_separates_same_service_changes_by_metric_terms_before_proximity() -> None:
    cause = change(POOL, T0 - timedelta(seconds=4), 26)
    same_service = change(RESERVATION_TTL, T0 - timedelta(seconds=2), 3, new_value="6m")  # 원인보다 가까움
    window = timedelta(seconds=300)
    signals = (POOL_PENDING, QUOTA_SERVER_ERROR)

    with_metrics = rank_changes(
        context(signals=signals), [cause, same_service], ChangeRankingMethod.B1, window
    )
    trace_only = rank_changes(context(), [cause, same_service], ChangeRankingMethod.B1, window)
    b0 = rank_changes(context(signals=signals), [cause, same_service], ChangeRankingMethod.B0, window)

    assert [r.change.key for r in with_metrics] == [POOL, RESERVATION_TTL]
    assert with_metrics[0].matched_terms == ("pool",) and with_metrics[1].matched_terms == ()
    assert [r.change.key for r in trace_only] == [RESERVATION_TTL, POOL]  # 지표 근거 없음 → 시간 근접
    assert [r.change.key for r in b0] == [RESERVATION_TTL, POOL] and b0[1].matched_terms == ("pool",)


def test_metric_terms_never_lift_change_above_better_service_tier() -> None:
    cause = change(POOL, T0 - timedelta(seconds=4), 26)
    path_decoy = change(ORCHESTRATOR_TIMEOUT, T0 - timedelta(seconds=1), 2)
    client_timeout = MetricSignalRef(
        "CLIENT_TIMEOUT", "agent-orchestrator", "m", "http_client_requests_seconds_count{}", 1.0
    )

    ranked = rank_changes(
        context(signals=(client_timeout,)),
        [path_decoy, cause],
        ChangeRankingMethod.B1,
        timedelta(seconds=300),
    )

    assert [r.change.key for r in ranked] == [POOL, ORCHESTRATOR_TIMEOUT]
    assert ranked[1].matched_terms == ("timeout",)


class FixedJudgments:
    def __init__(self, judged: list[JudgedEvent]) -> None:
        self.judged = judged
        self.methods: list[FingerprintMethod] = []

    def list_judged_events(self, method: FingerprintMethod, decisions=None) -> list[JudgedEvent]:
        self.methods.append(method)
        return list(self.judged)


def judged(
    incident_id: UUID | None,
    decision: Decision,
    at: datetime,
    candidate: RootCauseCandidate | None = QUOTA_TIMEOUT,
    event_id: UUID | None = None,
) -> JudgedEvent:
    return JudgedEvent(
        judgment_id=uuid4(),
        event_id=event_id or uuid4(),
        run_id="r-1",
        source="load.jsonl:1",
        observed_at=at,
        service="load-generator",
        error_code="UPSTREAM_TIMEOUT",
        category=ErrorCategory.SYSTEM_FAILURE,
        message="504",
        method=FingerprintMethod.A7,
        fingerprint="UPSTREAM_TIMEOUT | root_cause=usage-service",
        incident_id=incident_id,
        decision=decision,
        repeat_of=None,
        processing_ms=0.1,
        llm_tokens=0,
        evidence=JudgmentEvidence(candidate, EvidenceRef(EvidenceKind.TRACE, "t1", ("s1",))),
    )


def trace_evidence(
    event_id: UUID, services: tuple[str, ...], signals: tuple[MetricSignalRef, ...] = ()
) -> EventEvidence:
    return EventEvidence(
        event_id=event_id,
        run_id="r-1",
        kind=EvidenceKind.TRACE,
        candidate=QUOTA_TIMEOUT,
        collected_at=T0,
        processing_ms=0.1,
        trace_id="t1",
        trace_link=TraceLink.EDGE_SPAN_TIME_MATCH,
        span_path=tuple(SpanStep(f"s{i}", service, "op", 1.0, True) for i, service in enumerate(services)),
        metric_signals=signals,
    )


def _rank_fixture():
    incident = uuid4()
    first, second = uuid4(), uuid4()
    judgments = FixedJudgments(
        [
            judged(incident, Decision.ATTACHED, T0 + timedelta(seconds=2), event_id=second),
            judged(incident, Decision.NEW, T0, event_id=first),
            judged(None, Decision.DEFERRED, T0 - timedelta(seconds=1), candidate=None),
        ]
    )
    evidence = InMemoryEvidenceRepository()
    evidence.replace_run(
        "r-1",
        [
            trace_evidence(first, ("chat-api", "agent-orchestrator", "usage-service"), (POOL_PENDING,)),
            trace_evidence(second, ("chat-api", "agent-orchestrator")),
        ],
    )
    changes = InMemoryChangeRepository()
    for item in [
        change(POOL, T0 - timedelta(seconds=4), 26),
        change(LLM_TIMEOUT, T0 - timedelta(seconds=3.5), 2),
        change(ORCHESTRATOR_TIMEOUT, T0 - timedelta(seconds=3), 2),
        change("/aiops/target/chat-api/agent-orchestrator-read-timeout", T0 - timedelta(seconds=2.5), 2),
        change(RESERVATION_TTL, T0 - timedelta(seconds=1), 3, new_value="6m"),
    ]:
        changes.add(item)
    return incident, judgments, evidence, changes


def test_rank_changes_builds_incident_context_from_a7_judgments_and_evidence() -> None:
    incident, judgments, evidence, changes = _rank_fixture()

    (ranking,) = RankChanges(judgments, evidence, changes).execute(ChangeRankingMethod.B1, 300)

    assert judgments.methods == [FingerprintMethod.A7]
    assert ranking.context.incident_id == incident and ranking.context.started_at == T0
    assert ranking.context.root_cause == QUOTA_TIMEOUT
    assert ranking.context.path_services == {"chat-api", "agent-orchestrator", "usage-service"}
    assert "pool" in ranking.context.signal_terms["usage-service"]
    assert [r.change.key for r in ranking.candidates] == [
        POOL,
        RESERVATION_TTL,
        "/aiops/target/chat-api/agent-orchestrator-read-timeout",
        ORCHESTRATOR_TIMEOUT,
        LLM_TIMEOUT,
    ]


def test_rank_changes_b0_ranks_cause_last_when_decoys_are_closer() -> None:
    _, judgments, evidence, changes = _rank_fixture()

    (ranking,) = RankChanges(judgments, evidence, changes).execute(ChangeRankingMethod.B0, 300)

    assert ranking.candidates[-1].change.key == POOL and ranking.candidates[-1].rank == 5


def test_export_records_satisfy_change_ranking_contract() -> None:
    _, judgments, evidence, changes = _rank_fixture()
    rankings = RankChanges(judgments, evidence, changes).execute(ChangeRankingMethod.B1, 300)

    records = [export_record(ranking) for ranking in rankings]

    assert records and all(schema_errors(record, RANKING_SCHEMA) == [] for record in records)
    assert list(records[0]) == list(EXPORT_FIELDS) == list(RANKING_SCHEMA["properties"])
    assert records[0]["trace_path_services"] == ["agent-orchestrator", "chat-api", "usage-service"]


@pytest.mark.parametrize("example", RANKING_SCHEMA["examples"] + CHANGE_SCHEMA["examples"])
def test_contract_examples_satisfy_their_schema(example: dict[str, Any]) -> None:
    schema = RANKING_SCHEMA if "candidates" in example else CHANGE_SCHEMA
    assert schema_errors(example, schema) == []


def test_rank_changes_rejects_non_positive_window() -> None:
    _, judgments, evidence, changes = _rank_fixture()
    with pytest.raises(ValueError, match="window_seconds"):
        RankChanges(judgments, evidence, changes).execute(ChangeRankingMethod.B1, 0)


# --- 명령 ---


@pytest.fixture
def wired_changes(monkeypatch):
    _, judgments, evidence, _ = _rank_fixture()
    changes = InMemoryChangeRepository()
    connection = SimpleNamespace(transaction=contextlib.nullcontext)
    monkeypatch.setattr(cli, "connect", lambda: contextlib.nullcontext(connection))
    monkeypatch.setattr(cli, "migrate", lambda _connection: [])
    monkeypatch.setattr(cli, "PostgresChangeRepository", lambda _connection: changes)
    monkeypatch.setattr(cli, "PostgresJudgmentRepository", lambda _connection: judgments)
    monkeypatch.setattr(cli, "PostgresEvidenceRepository", lambda _connection: evidence)
    return changes


def _run(argv: list[str]) -> tuple[int, str]:
    out = io.StringIO()
    return cli.main(argv, stdout=out), out.getvalue()


def test_cli_collect_changes_then_rank_changes_writes_contract_jsonl(wired_changes, tmp_path: Path) -> None:
    run_dir = tmp_path / "runs" / "r-1"
    run_dir.mkdir(parents=True)
    (tmp_path / "runs" / "r-old").mkdir()
    records = [
        {
            "changed_at": (T0 - timedelta(seconds=seconds)).isoformat(),
            "target_service": target_service_of(key),
            "kind": "ssm-parameter",
            "key": key,
            "previous_value": "10",
            "new_value": "2",
            "version": 5,
            "actor": "experiment-runner",
        }
        for key, seconds in [(POOL, 4), (LLM_TIMEOUT, 3)]
    ]
    (run_dir / "changes.jsonl").write_text("".join(json.dumps(r) + "\n" for r in records))
    out_file = tmp_path / "rankings.jsonl"

    collected = _run(["collect-changes", "--runs-dir", str(tmp_path / "runs"), "--run-id", "r-1", "r-old"])
    repeated = _run(["collect-changes", "--runs-dir", str(tmp_path / "runs"), "--run-id", "r-1"])
    ranked = _run(["rank-changes", "--method", "b0", "--out", str(out_file)])

    assert collected == (0, "r-1: changes=2 inserted=2 duplicates=0\nr-old: changes=absent\n")
    assert repeated == (0, "r-1: changes=2 inserted=0 duplicates=2\n")
    assert ranked[0] == 0 and "b0: incidents=1 with_candidates=1 window_seconds=300" in ranked[1]
    (line,) = [json.loads(text) for text in out_file.read_text().splitlines()]
    assert [c["key"] for c in line["candidates"]] == [LLM_TIMEOUT, POOL]
    assert schema_errors(line, RANKING_SCHEMA) == []


def test_cli_collect_changes_requires_a_source(wired_changes) -> None:
    assert _run(["collect-changes"])[0] == 2
    assert _run(["collect-changes", "--run-id", "r-1"])[0] == 2
