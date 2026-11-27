import pytest
from factories import FIXTURE_RUNS, ingest_fixture_runs

from incident_intelligence.ingestion.adapters.postgres_event_repository import PostgresEventRepository
from incident_intelligence.ingestion.adapters.run_directory import RunDirectoryReader
from incident_intelligence.ingestion.application.ingest_run import IngestRun

pytestmark = pytest.mark.integration


def test_event_repository_round_trips_events_and_ignores_duplicate_sources(connection):
    repository = PostgresEventRepository(connection)
    reader = RunDirectoryReader(FIXTURE_RUNS)

    first = IngestRun(repository).execute(reader.read("r-fixture-a"))
    second = IngestRun(repository).execute(reader.read("r-fixture-a"))

    assert (first.inserted, second.inserted) == (6, 0)
    stored = repository.list_events("r-fixture-a")
    assert len(stored) == 6
    assert stored == sorted(stored, key=lambda event: (event.observed_at, event.source))
    edge = next(event for event in stored if event.source == "logs/chat-api.log:2")
    assert edge.service == "chat-api"
    assert edge.error_code == "UPSTREAM_TIMEOUT"
    assert edge.trace_id is not None


def test_event_repository_lists_runs_in_start_order(connection):
    ingest_fixture_runs(PostgresEventRepository(connection))

    assert [run.run_id for run in PostgresEventRepository(connection).list_runs()] == [
        "r-fixture-b",
        "r-fixture-a",
    ]
