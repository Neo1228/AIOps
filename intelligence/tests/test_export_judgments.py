import contextlib
from uuid import UUID

from factories import T0, TickingClock, make_event, make_run
from in_memory_correlation import InMemoryIncidentRepository, InMemoryJudgmentRepository
from in_memory_ingestion import InMemoryEventRepository

from incident_intelligence.correlation.application.classify_events import ClassifyEvents
from incident_intelligence.correlation.application.export_judgments import EXPORT_FIELDS, export_judgments
from incident_intelligence.correlation.domain.fingerprint import FingerprintMethod
from incident_intelligence.ingestion.domain.event import ErrorCategory


def test_export_record_follows_shared_contract_fields_and_formats():
    events = InMemoryEventRepository()
    incidents = InMemoryIncidentRepository()
    judgments = InMemoryJudgmentRepository(events)
    events.save_run(make_run("r-1", 0))
    events.add_events(
        [
            make_event("r-1", "logs/chat-api.log:3", "timeout"),
            make_event(
                "r-1",
                "load.jsonl:9",
                "http_response status=400",
                "INVALID_MESSAGE",
                ErrorCategory.POLICY_REJECTION,
            ),
        ]
    )
    ClassifyEvents(events, incidents, incidents, judgments, contextlib.nullcontext, TickingClock()).execute(
        FingerprintMethod.A2_LOCATION
    )

    records = export_judgments(judgments, FingerprintMethod.A2_LOCATION)

    assert [tuple(record) for record in records] == [EXPORT_FIELDS, EXPORT_FIELDS]
    ignored, new = sorted(records, key=lambda record: record["decision"])
    assert new["decision"] == "NEW"
    assert UUID(new["event_id"]) and UUID(new["incident_id"])
    assert new["observed_at"] == T0.isoformat()
    assert new["method"] == "a2-location"
    assert new["category"] == "SYSTEM_FAILURE"
    assert new["repeat_of"] is None
    assert new["llm_tokens"] == 0
    assert isinstance(new["processing_ms"], float)
    assert ignored["decision"] == "IGNORED"
    assert ignored["incident_id"] is None
    assert ignored["category"] == "POLICY_REJECTION"
    assert ignored["source"] == "load.jsonl:9"
