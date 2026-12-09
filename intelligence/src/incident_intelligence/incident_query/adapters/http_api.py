"""Incident 조회 HTTP API (contracts/http/intelligence-api.openapi.yaml, ADR-0069). 읽기 전용 GET만 제공."""

from __future__ import annotations

import hmac
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Annotated, Any
from uuid import UUID

import psycopg
from fastapi import Depends, FastAPI, Header, HTTPException, Query

from incident_intelligence.incident_query.application.ports import (
    IncidentNotFoundError,
    ScopeNotFoundError,
)
from incident_intelligence.incident_query.application.queries import (
    IncidentDetail,
    IncidentQueries,
    IncidentView,
)
from incident_intelligence.incident_query.domain.incident import (
    IncidentOutcome,
    TimelineEntry,
)

SCHEMA_PATTERN = r"^[a-z][a-z0-9_]{0,62}$"
SchemaParam = Annotated[str, Query(pattern=SCHEMA_PATTERN)]
NOT_COMPUTED_KPI = ["human_call_precision", "wrong_auto_action_rate"]


def iso(value: datetime | None) -> str | None:
    return None if value is None else value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def summary_json(schema: str, view: IncidentView) -> dict[str, Any]:
    record = view.record
    window = record.window
    triage = record.triage
    remediation = record.remediation
    return {
        "incident_id": str(record.incident_id),
        "schema": schema,
        "detected_at": iso(record.detected_at),
        "first_alert_at": iso(record.first_alert_at),
        "outcome": record.outcome.value,
        "root_cause": record.root_cause,
        "root_service": record.root_service,
        "alert_count": record.alert_count,
        "triage": None if triage is None else {"action": triage.action, "reason": triage.reason},
        "remediation": None
        if remediation is None
        else {
            "runbook": remediation.runbook,
            "level": remediation.level,
            "state": remediation.state,
            "confidence": remediation.confidence,
            "novelty": remediation.novelty,
            "reason": remediation.reason,
            "proposed_at": iso(remediation.proposed_at),
            "finished_at": iso(remediation.finished_at),
        },
        "human_interventions": record.human_interventions,
        "rollbacks": record.rollbacks,
        "correlated_to": str(triage.correlated_to) if triage is not None and triage.correlated_to else None,
        "repeat_of": str(record.repeat_of) if record.repeat_of else None,
        "trace_id": view.trace_id,
        "evidence_window": None if window is None else {"from": iso(window.start), "to": iso(window.end)},
    }


def timeline_json(entry: TimelineEntry) -> dict[str, Any]:
    return {
        "at": iso(entry.at),
        "kind": entry.kind,
        "name": entry.name,
        "actor": entry.actor,
        "human": entry.human,
        "service": entry.service,
        "reason": entry.reason,
        "detail": entry.detail,
    }


def detail_json(detail: IncidentDetail) -> dict[str, Any]:
    body = summary_json(detail.schema, detail.view)
    body["timeline"] = [timeline_json(entry) for entry in detail.timeline]
    body["timeline_truncated"] = detail.timeline_truncated
    return body


def create_app(
    queries: IncidentQueries, token: str = "", health: Callable[[], None] = lambda: None
) -> FastAPI:
    app = FastAPI(title="Incident Intelligence Query API", version="0.1.0")

    def authorize(authorization: Annotated[str | None, Header()] = None) -> None:
        if token and not hmac.compare_digest(authorization or "", f"Bearer {token}"):
            raise HTTPException(status_code=401, detail="invalid token")

    secured = [Depends(authorize)]

    def guarded(call: Callable[[], dict[str, Any]]) -> dict[str, Any]:
        try:
            return call()
        except ScopeNotFoundError as error:
            raise HTTPException(status_code=404, detail=f"unknown schema: {error}") from error
        except IncidentNotFoundError as error:
            raise HTTPException(status_code=404, detail=f"unknown incident: {error}") from error
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        except psycopg.OperationalError as error:
            raise HTTPException(status_code=503, detail="analysis database unavailable") from error

    @app.get("/health")
    def get_health() -> dict[str, str]:
        try:
            health()
        except psycopg.OperationalError as error:
            raise HTTPException(status_code=503, detail="analysis database unavailable") from error
        return {"status": "UP"}

    @app.get("/v1/scopes", dependencies=secured)
    def list_scopes() -> dict[str, Any]:
        def run() -> dict[str, Any]:
            return {
                "scopes": [
                    {
                        "schema": scope.schema,
                        "kind": "OPERATIONAL" if scope.operational else "EXPERIMENT",
                        "incidents": scope.incidents,
                    }
                    for scope in queries.scopes()
                ]
            }

        return guarded(run)

    @app.get("/v1/incidents", dependencies=secured)
    def list_incidents(
        schema: SchemaParam = "public",
        since: datetime | None = None,
        days: Annotated[int | None, Query(ge=1, le=3650)] = None,
        outcome: IncidentOutcome | None = None,
        primary_only: bool = False,
        limit: Annotated[int, Query(ge=1, le=50)] = 20,
    ) -> dict[str, Any]:
        def run() -> dict[str, Any]:
            page = queries.list_incidents(schema, since, days, outcome, limit, primary_only)
            return {
                "schema": page.schema,
                "since": iso(page.since),
                "total": page.total,
                "limit": page.limit,
                "outcome_counts": page.outcome_counts,
                "items": [summary_json(page.schema, view) for view in page.items],
            }

        return guarded(run)

    @app.get("/v1/incidents/{incident_id}", dependencies=secured)
    def get_incident(incident_id: UUID, schema: SchemaParam = "public") -> dict[str, Any]:
        return guarded(lambda: detail_json(queries.get_incident(schema, incident_id)))

    @app.get("/v1/kpi", dependencies=secured)
    def get_kpi(
        schema: Annotated[list[str] | None, Query()] = None,
        all_experiments: bool = False,
        since: datetime | None = None,
        days: Annotated[int | None, Query(ge=1, le=3650)] = None,
    ) -> dict[str, Any]:
        def run() -> dict[str, Any]:
            report = queries.automation_kpi(schema or [], all_experiments, since, days)
            body: dict[str, Any] = {"schemas": report.schemas, "since": iso(report.since)}
            body.update(report.kpi.to_dict())
            body["not_computed"] = NOT_COMPUTED_KPI
            return body

        return guarded(run)

    return app
