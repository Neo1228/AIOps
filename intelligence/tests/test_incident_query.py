"""incident_query: 처리 결과 분류, 근거 구간, 조회 유스케이스, HTTP 계약 (ADR-0069)."""

from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient

from incident_intelligence.incident_query.adapters.http_api import create_app
from incident_intelligence.incident_query.application.ports import (
    IncidentNotFoundError,
    Scope,
    ScopeNotFoundError,
)
from incident_intelligence.incident_query.application.queries import IncidentQueries, resolve_since
from incident_intelligence.incident_query.domain.incident import (
    IncidentOutcome,
    IncidentRecord,
    RemediationSummary,
    TimelineEntry,
    TriageDecision,
    evidence_window,
)
from incident_intelligence.monitoring.application.automation_kpi import IncidentKpiRow

NOW = datetime(2026, 12, 9, 12, 0, tzinfo=UTC)
FIRST_ALERT = NOW - timedelta(hours=1)


def remediation(state: str, level: int, finished: bool = True) -> RemediationSummary:
    return RemediationSummary(
        remediation_id=uuid4(),
        runbook="raise-provider-timeout-chain",
        level=level,
        state=state,
        confidence="STRONG",
        novelty="NEW",
        reason="SIGNALS_NORMAL",
        root_service="llm-provider",
        proposed_at=FIRST_ALERT + timedelta(minutes=2),
        finished_at=FIRST_ALERT + timedelta(minutes=5) if finished else None,
    )


def record(
    offset_minutes: int = 0,
    triage: TriageDecision | None = None,
    remediation_summary: RemediationSummary | None = None,
    human: int = 0,
    group: str | None = None,
) -> IncidentRecord:
    detected = FIRST_ALERT + timedelta(minutes=offset_minutes + 1)
    return IncidentRecord(
        incident_id=uuid4(),
        group_key=group or f"g-{offset_minutes}",
        detected_at=detected,
        first_alert_at=FIRST_ALERT + timedelta(minutes=offset_minutes),
        alert_count=2,
        repeat_of=None,
        triage=triage,
        remediation=remediation_summary,
        judged_root_cause="judged cause",
        human_interventions=human,
        rollbacks=0,
    )


@pytest.mark.parametrize(
    ("triage_action", "remediation_summary", "expected"),
    [
        (None, remediation("VERIFIED", 3), IncidentOutcome.AUTO_REMEDIATED),
        (None, remediation("VERIFIED", 2), IncidentOutcome.REMEDIATED_WITH_APPROVAL),
        (None, remediation("PAGED", 1), IncidentOutcome.HUMAN_REQUIRED),
        (None, remediation("AWAITING_APPROVAL", 2, finished=False), IncidentOutcome.HUMAN_REQUIRED),
        (None, remediation("EXECUTING", 3, finished=False), IncidentOutcome.IN_PROGRESS),
        ("PAGE", None, IncidentOutcome.HUMAN_REQUIRED),
        ("AUTO_CLOSE", None, IncidentOutcome.AUTO_CLOSED),
        ("CORRELATE", None, IncidentOutcome.CORRELATED),
        ("REMEDIATE", None, IncidentOutcome.IN_PROGRESS),
        (None, None, IncidentOutcome.UNTRIAGED),
    ],
)
def test_outcome_follows_remediation_state_before_triage_decision(
    triage_action, remediation_summary, expected
) -> None:
    triage = None if triage_action is None else TriageDecision(triage_action, "REASON")

    assert record(triage=triage, remediation_summary=remediation_summary).outcome == expected


def test_remediation_state_wins_over_triage_decision() -> None:
    result = record(
        triage=TriageDecision("REMEDIATE", "NEW_SIGNATURE"), remediation_summary=remediation("PAGED", 0)
    )

    assert result.outcome == IncidentOutcome.HUMAN_REQUIRED


def test_root_cause_prefers_triage_over_judgment() -> None:
    with_triage = record(triage=TriageDecision("REMEDIATE", "R", root_cause="triage cause"))

    assert with_triage.root_cause == "triage cause"
    assert record().root_cause == "judged cause"


def test_evidence_window_covers_first_alert_to_finish_with_margin() -> None:
    result = evidence_window(record(remediation_summary=remediation("VERIFIED", 3)))

    assert result is not None
    assert result.start == FIRST_ALERT - timedelta(minutes=5)
    assert result.end == FIRST_ALERT + timedelta(minutes=10)


def test_evidence_window_is_none_without_first_alert() -> None:
    base = record()
    without_alert = IncidentRecord(**{**base.__dict__, "first_alert_at": None})

    assert evidence_window(without_alert) is None


def test_evidence_window_is_cut_to_24_hours() -> None:
    long_run = remediation("VERIFIED", 3)
    long_run = RemediationSummary(**{**long_run.__dict__, "finished_at": FIRST_ALERT + timedelta(days=3)})

    result = evidence_window(record(remediation_summary=long_run))

    assert result is not None
    assert result.end - result.start == timedelta(hours=24)
    assert result.end == FIRST_ALERT + timedelta(days=3, minutes=5)


def test_resolve_since_rejects_both_parameters() -> None:
    with pytest.raises(ValueError, match="동시에"):
        resolve_since(NOW, 3, 7, NOW)


def test_resolve_since_defaults_to_days_and_treats_naive_time_as_utc() -> None:
    assert resolve_since(None, None, 7, NOW) == NOW - timedelta(days=7)
    assert resolve_since(None, 2, 7, NOW) == NOW - timedelta(days=2)
    assert resolve_since(datetime(2026, 12, 1), None, 7, NOW) == datetime(2026, 12, 1, tzinfo=UTC)


class InMemoryReader:
    def __init__(self, records: list[IncidentRecord], traces: dict[str, str] | None = None) -> None:
        self.records = records
        self.traces = traces or {}

    def records_since(self, since: datetime) -> list[IncidentRecord]:
        return sorted(
            (r for r in self.records if r.detected_at >= since), key=lambda r: r.detected_at, reverse=True
        )

    def find_record(self, incident_id: UUID) -> IncidentRecord | None:
        return next((r for r in self.records if r.incident_id == incident_id), None)

    def trace_ids(self, group_keys: list[str]) -> dict[str, str]:
        return {key: self.traces[key] for key in group_keys if key in self.traces}

    def timeline(self, record: IncidentRecord, alert_limit: int) -> tuple[list[TimelineEntry], bool]:
        return (
            [
                TimelineEntry(FIRST_ALERT, "ALERT", "TIMEOUT", "watch", service="chat-api"),
                TimelineEntry(FIRST_ALERT + timedelta(minutes=3), "REMEDIATION", "VERIFIED", "remediation"),
            ],
            False,
        )

    def kpi_rows(self, since: datetime) -> list[IncidentKpiRow]:
        return [
            IncidentKpiRow(
                incident_id=str(r.incident_id),
                detected_at=r.detected_at,
                first_alert_at=r.first_alert_at,
                level=r.remediation.level if r.remediation else None,
                state=r.remediation.state if r.remediation else None,
                finished_at=r.remediation.finished_at if r.remediation else None,
                human_interventions=r.human_interventions,
                rollbacks=r.rollbacks,
                page_decisions=1 if r.triage and r.triage.action == "PAGE" else 0,
            )
            for r in self.records
            if r.detected_at >= since
        ]


class InMemoryCatalog:
    def __init__(self, scopes: list[Scope]) -> None:
        self._scopes = scopes

    def scopes(self) -> list[Scope]:
        return self._scopes


def queries_over(readers: dict[str, InMemoryReader]) -> IncidentQueries:
    @contextmanager
    def open_reader(schema: str):
        yield readers[schema]

    catalog = InMemoryCatalog([Scope(name, len(reader.records)) for name, reader in readers.items()])
    return IncidentQueries(catalog, open_reader, clock=lambda: NOW)


def sample_readers() -> dict[str, InMemoryReader]:
    auto = record(0, remediation_summary=remediation("VERIFIED", 3), group="g-auto")
    paged = record(10, triage=TriageDecision("PAGE", "NEW_SIGNATURE"), group="g-paged", human=1)
    correlated = record(20, triage=TriageDecision("CORRELATE", "SAME_FAULT", correlated_to=auto.incident_id))
    old = IncidentRecord(
        **{**record(0, group="g-old").__dict__, "detected_at": NOW - timedelta(days=40)},
    )
    return {
        "public": InMemoryReader([auto, paged, correlated, old], traces={"g-auto": "a" * 32}),
        "p8_x": InMemoryReader([record(0, remediation_summary=remediation("PAGED", 0))]),
    }


def test_list_incidents_filters_window_outcome_and_limit() -> None:
    queries = queries_over(sample_readers())

    page = queries.list_incidents("public", None, None, None, 2)

    assert page.total == 3
    assert [view.record.outcome for view in page.items] == [
        IncidentOutcome.CORRELATED,
        IncidentOutcome.HUMAN_REQUIRED,
    ]
    assert page.outcome_counts == {"AUTO_REMEDIATED": 1, "HUMAN_REQUIRED": 1, "CORRELATED": 1}
    only_auto = queries.list_incidents("public", None, None, IncidentOutcome.AUTO_REMEDIATED, 20)
    assert only_auto.total == 1
    assert only_auto.items[0].trace_id == "a" * 32
    assert queries.list_incidents("public", None, 60, None, 20).total == 4
    primary = queries.list_incidents("public", None, None, None, 20, primary_only=True)
    assert primary.total == 2
    assert primary.outcome_counts["CORRELATED"] == 1


def test_list_incidents_rejects_unknown_schema() -> None:
    with pytest.raises(ScopeNotFoundError):
        queries_over(sample_readers()).list_incidents("nope", None, None, None, 5)


def test_get_incident_returns_timeline_and_raises_when_missing() -> None:
    readers = sample_readers()
    queries = queries_over(readers)
    target = readers["public"].records[0]

    detail = queries.get_incident("public", target.incident_id)

    assert detail.view.trace_id == "a" * 32
    assert [entry.kind for entry in detail.timeline] == ["ALERT", "REMEDIATION"]
    with pytest.raises(IncidentNotFoundError):
        queries.get_incident("public", uuid4())


def test_automation_kpi_matches_compute_over_selected_schemas() -> None:
    queries = queries_over(sample_readers())

    operational = queries.automation_kpi([], False, None, None)
    experiments = queries.automation_kpi([], True, None, 3650)

    assert operational.schemas == ["public"]
    assert (operational.kpi.incidents, operational.kpi.auto_verified, operational.kpi.human_calls) == (
        3,
        1,
        1,
    )
    assert operational.kpi.human_interventions == 1
    assert experiments.schemas == ["p8_x"]
    assert (experiments.kpi.incidents, experiments.kpi.paged) == (1, 1)
    with pytest.raises(ScopeNotFoundError):
        queries.automation_kpi(["nope"], False, None, None)


def client_over(readers: dict[str, InMemoryReader], token: str = "") -> TestClient:
    return TestClient(create_app(queries_over(readers), token=token))


def test_http_incident_list_uses_contract_fields() -> None:
    client = client_over(sample_readers())

    body = client.get("/v1/incidents", params={"outcome": "AUTO_REMEDIATED"}).json()

    assert body["schema"] == "public"
    assert body["total"] == 1
    item = body["items"][0]
    assert item["outcome"] == "AUTO_REMEDIATED"
    assert item["trace_id"] == "a" * 32
    assert item["evidence_window"]["from"].endswith("Z")
    assert item["remediation"]["state"] == "VERIFIED"
    assert item["triage"] is None


def test_http_incident_detail_and_errors() -> None:
    readers = sample_readers()
    client = client_over(readers)
    known = readers["public"].records[0].incident_id

    detail = client.get(f"/v1/incidents/{known}")
    assert detail.status_code == 200
    assert [entry["kind"] for entry in detail.json()["timeline"]] == ["ALERT", "REMEDIATION"]
    assert detail.json()["timeline_truncated"] is False
    assert client.get(f"/v1/incidents/{uuid4()}").status_code == 404
    assert client.get("/v1/incidents", params={"schema": "missing"}).status_code == 404
    assert client.get("/v1/incidents", params={"schema": "Bad-Name"}).status_code == 422
    assert client.get("/v1/incidents", params={"limit": 51}).status_code == 422
    both = client.get("/v1/incidents", params={"days": 3, "since": "2026-12-01T00:00:00Z"})
    assert both.status_code == 422


def test_http_kpi_matches_cli_fields() -> None:
    client = client_over(sample_readers())

    body = client.get("/v1/kpi", params={"days": 30}).json()

    assert body["schemas"] == ["public"]
    assert body["incidents"] == 3
    assert body["auto_verified"] == 1
    assert body["auto_resolution_rate"] == round(1 / 3, 4)
    assert body["not_computed"] == ["human_call_precision", "wrong_auto_action_rate"]
    multi = client.get("/v1/kpi", params={"schema": ["public", "p8_x"]}).json()
    assert multi["schemas"] == ["public", "p8_x"]
    assert multi["incidents"] == 4


def test_http_scopes_lists_operational_and_experiment() -> None:
    body = client_over(sample_readers()).get("/v1/scopes").json()

    assert body["scopes"] == [
        {"schema": "public", "kind": "OPERATIONAL", "incidents": 4},
        {"schema": "p8_x", "kind": "EXPERIMENT", "incidents": 1},
    ]


def test_http_requires_bearer_token_when_configured() -> None:
    client = client_over(sample_readers(), token="secret")

    assert client.get("/v1/kpi").status_code == 401
    assert client.get("/v1/kpi", headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert client.get("/v1/kpi", headers={"Authorization": "Bearer secret"}).status_code == 200
    assert client.get("/health").status_code == 200


def test_http_maps_database_failure_to_503() -> None:
    def broken() -> None:
        raise psycopg.OperationalError("down")

    app = create_app(queries_over(sample_readers()), health=broken)

    assert TestClient(app).get("/health").status_code == 503


def test_http_exposes_no_write_methods() -> None:
    client = client_over(sample_readers())

    for path in ("/v1/incidents", "/v1/kpi", "/v1/scopes"):
        assert client.post(path).status_code == 405
        assert client.delete(path).status_code == 405
