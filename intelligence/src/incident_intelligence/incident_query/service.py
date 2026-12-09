"""intelligence-api 실행 조립: 환경 변수 → 읽기 전용 PostgreSQL 조회 + HTTP 앱 (ADR-0069)."""

from __future__ import annotations

import os
from contextlib import contextmanager

from fastapi import FastAPI

from incident_intelligence.incident_query.adapters.http_api import create_app
from incident_intelligence.incident_query.adapters.postgres_incident_reader import (
    PostgresIncidentReader,
    PostgresScopeCatalog,
    connect_read_only,
)
from incident_intelligence.incident_query.application.queries import IncidentQueries

TOKEN_ENV = "INTELLIGENCE_API_TOKEN"


def app_from_environment() -> FastAPI:
    @contextmanager
    def open_reader(schema: str):
        with connect_read_only(schema) as connection:
            yield PostgresIncidentReader(connection)

    def check_database() -> None:
        with connect_read_only("public") as connection:
            connection.execute("SELECT 1")

    queries = IncidentQueries(PostgresScopeCatalog(), open_reader)
    return create_app(queries, token=os.environ.get(TOKEN_ENV, ""), health=check_database)
