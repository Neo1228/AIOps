from datetime import UTC, datetime
from uuid import uuid4

from incident_intelligence.correlation.domain.fingerprint import FingerprintMethod
from incident_intelligence.retrieval.adapters.bedrock_knowledge_base_incident_matcher import (
    BedrockKnowledgeBaseIncidentMatcher,
)


class FakeBedrock:
    def __init__(self, results):
        self.results = results
        self.requests = []

    def retrieve(self, **kwargs):
        self.requests.append(kwargs)
        return {"retrievalResults": self.results}


def result(score: float, **metadata_overrides):
    metadata = {
        "incident_id": str(uuid4()),
        "method": "a4",
        "fingerprint": "fp-1",
        "run_id": "r-1",
        "status": "RESOLVED",
        "detected_at": "2026-12-01T00:00:00+00:00",
        "resolved_at": "2026-12-01T00:10:00+00:00",
    }
    metadata.update(metadata_overrides)
    return {"score": score, "metadata": metadata}


def matcher(results):
    return BedrockKnowledgeBaseIncidentMatcher("kb-1", "us-east-1", client=FakeBedrock(results))


def test_maps_bedrock_results_to_incidents_and_deduplicates() -> None:
    first = result(0.7)
    second = result(0.9)
    second["metadata"]["incident_id"] = first["metadata"]["incident_id"]
    client = FakeBedrock([first, second])
    finder = BedrockKnowledgeBaseIncidentMatcher("kb-1", "us-east-1", client=client)

    matches = finder.find_similar(FingerprintMethod.A4, "timeout", limit=5)

    assert len(matches) == 1
    assert matches[0].score == 0.9
    assert matches[0].incident.method is FingerprintMethod.A4
    assert client.requests[0]["knowledgeBaseId"] == "kb-1"


def test_filters_method_status_run_and_before() -> None:
    uuid = uuid4()
    finder = matcher(
        [
            result(0.9, method="a2"),
            result(0.8, status="DETECTED"),
            result(0.7, run_id="excluded"),
            result(0.6, resolved_at="2026-12-02T00:00:00+00:00"),
            result(0.5, incident_id=str(uuid)),
        ]
    )

    matches = finder.find_similar(
        FingerprintMethod.A4,
        "timeout",
        before=datetime(2026, 12, 1, 1, tzinfo=UTC),
        exclude_run="excluded",
    )

    assert len(matches) == 1
    assert matches[0].incident.incident_id == uuid


def test_empty_document_does_not_call_bedrock() -> None:
    client = FakeBedrock([])
    finder = BedrockKnowledgeBaseIncidentMatcher("kb-1", "us-east-1", client=client)

    assert finder.find_similar(FingerprintMethod.A4, "  ") == []
    assert client.requests == []
