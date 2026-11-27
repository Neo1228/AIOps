from datetime import UTC, datetime

import pytest
from factories import FIXTURE_RUNS
from in_memory_ingestion import InMemoryEventRepository

from incident_intelligence.ingestion.adapters.run_directory import RunDirectoryReader
from incident_intelligence.ingestion.application.ingest_run import IngestRun


def test_ingest_selects_error_events_and_counts_unparsed_lines_when_run_has_mixed_logs():
    events = InMemoryEventRepository()

    report = IngestRun(events).execute(RunDirectoryReader(FIXTURE_RUNS).read("r-fixture-a"))

    # 로그 6줄(JSON 4 + 일반 텍스트 2), 부하 4건(201 1 + 504 2 + 400 1)
    assert report.log_lines == 6
    assert report.unparsed_log_lines == 2
    assert report.load_records == 4
    assert report.error_events == 6
    assert report.inserted == 6
    assert sorted(event.source for event in events.list_events("r-fixture-a")) == [
        "load.jsonl:2",
        "load.jsonl:3",
        "load.jsonl:4",
        "logs/agent-orchestrator.log:1",
        "logs/chat-api.log:2",
        "logs/chat-api.log:3",
    ]


def test_ingest_stores_run_times_from_manifest():
    events = InMemoryEventRepository()

    IngestRun(events).execute(RunDirectoryReader(FIXTURE_RUNS).read("r-fixture-a"))

    run = events.list_runs()[0]
    assert run.started_at == datetime(2026, 11, 27, 14, 0, 30, 441000, tzinfo=UTC)
    assert run.ended_at == datetime(2026, 11, 27, 14, 3, 0, 649000, tzinfo=UTC)


def test_ingest_inserts_nothing_when_same_run_ingested_twice():
    events = InMemoryEventRepository()
    reader = RunDirectoryReader(FIXTURE_RUNS)

    IngestRun(events).execute(reader.read("r-fixture-a"))
    second = IngestRun(events).execute(reader.read("r-fixture-a"))

    assert second.error_events == 6
    assert second.inserted == 0
    assert second.duplicates == 6
    assert len(events.events) == 6


def test_ingest_skips_all_log_lines_when_logs_predate_json_logging(tmp_path):
    run = tmp_path / "r-text"
    (run / "logs").mkdir(parents=True)
    (run / "logs" / "chat-api.log").write_text(
        "chat-api-1  | 2026-11-27T12:36:20.1Z 2026-11-27 12:36:20.123 WARN 1 --- [main] a.b.C : slow\n"
    )
    (run / "load.jsonl").write_text(
        '{"ts": "2026-11-27T12:36:21.0+00:00", "status": 400, "error_code": "INVALID_MESSAGE"}\n'
    )

    report = IngestRun(InMemoryEventRepository()).execute(RunDirectoryReader(tmp_path).read("r-text"))

    assert report.unparsed_log_lines == 1
    assert report.error_events == 1


def test_ingest_derives_run_start_from_events_when_manifest_missing(tmp_path):
    run = tmp_path / "r-nomanifest"
    run.mkdir()
    (run / "load.jsonl").write_text(
        '{"ts": "2026-11-27T12:00:05+00:00", "status": 504, "error_code": "UPSTREAM_TIMEOUT"}\n'
        '{"ts": "2026-11-27T12:00:01+00:00", "status": 504, "error_code": "UPSTREAM_TIMEOUT"}\n'
    )
    events = InMemoryEventRepository()

    IngestRun(events).execute(RunDirectoryReader(tmp_path).read("r-nomanifest"))

    stored = events.list_runs()[0]
    assert stored.started_at == datetime(2026, 11, 27, 12, 0, 1, tzinfo=UTC)
    assert stored.ended_at == datetime(2026, 11, 27, 12, 0, 5, tzinfo=UTC)


def test_reader_fails_when_run_directory_missing(tmp_path):
    with pytest.raises(FileNotFoundError):
        RunDirectoryReader(tmp_path).read("r-missing")
