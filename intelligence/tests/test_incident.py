from uuid import uuid4

import pytest
from factories import T0

from incident_intelligence.correlation.domain.fingerprint import FingerprintMethod
from incident_intelligence.correlation.domain.incident import (
    IllegalStatusTransitionError,
    Incident,
    IncidentStatus,
)

ALLOWED = {
    (IncidentStatus.DETECTED, IncidentStatus.INVESTIGATING),
    (IncidentStatus.DETECTED, IncidentStatus.RESOLVED),
    (IncidentStatus.INVESTIGATING, IncidentStatus.UNDER_REVIEW),
    (IncidentStatus.INVESTIGATING, IncidentStatus.RESOLVED),
    (IncidentStatus.UNDER_REVIEW, IncidentStatus.CONFIRMED),
    (IncidentStatus.UNDER_REVIEW, IncidentStatus.RESOLVED),
    (IncidentStatus.CONFIRMED, IncidentStatus.MITIGATED),
    (IncidentStatus.CONFIRMED, IncidentStatus.RESOLVED),
    (IncidentStatus.MITIGATED, IncidentStatus.RESOLVED),
}
ALL_PAIRS = [(a, b) for a in IncidentStatus for b in IncidentStatus]


def incident_in(status: IncidentStatus) -> Incident:
    incident = Incident.detect(uuid4(), FingerprintMethod.A2, "fp", "r-1", T0)
    incident.status = status
    return incident


def move(incident: Incident, to_status: IncidentStatus) -> None:
    {
        IncidentStatus.INVESTIGATING: incident.start_investigation,
        IncidentStatus.UNDER_REVIEW: incident.request_review,
        IncidentStatus.CONFIRMED: incident.confirm,
        IncidentStatus.MITIGATED: incident.mitigate,
        IncidentStatus.RESOLVED: lambda: incident.resolve(T0),
        IncidentStatus.DETECTED: lambda: incident._move_to(IncidentStatus.DETECTED),
    }[to_status]()


@pytest.mark.parametrize(("from_status", "to_status"), ALL_PAIRS)
def test_transition_succeeds_only_when_listed_in_transition_table(from_status, to_status):
    incident = incident_in(from_status)

    if (from_status, to_status) in ALLOWED:
        move(incident, to_status)
        assert incident.status is to_status
    else:
        with pytest.raises(IllegalStatusTransitionError):
            move(incident, to_status)
        assert incident.status is from_status


def test_allowed_next_matches_transition_table():
    assert {(a, b) for a in IncidentStatus for b in a.allowed_next()} == ALLOWED


def test_resolved_is_only_terminal_status():
    assert [status for status in IncidentStatus if status.is_terminal] == [IncidentStatus.RESOLVED]


def test_detect_starts_in_detected_with_repeat_link():
    past = uuid4()

    incident = Incident.detect(uuid4(), FingerprintMethod.A1, "fp", "r-2", T0, repeat_of=past)

    assert incident.status is IncidentStatus.DETECTED
    assert incident.repeat_of == past
    assert incident.resolved_at is None


def test_resolve_records_resolution_time():
    incident = incident_in(IncidentStatus.DETECTED)

    incident.resolve(T0)

    assert incident.resolved_at == T0
