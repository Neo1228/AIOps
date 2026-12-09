from datetime import UTC, datetime, timedelta

from incident_intelligence.monitoring.application.automation_kpi import IncidentKpiRow, compute

START = datetime(2026, 12, 1, tzinfo=UTC)


def row(offset: int, **overrides) -> IncidentKpiRow:
    values = {
        "incident_id": f"i-{offset}",
        "detected_at": START + timedelta(seconds=offset),
        "first_alert_at": START,
        "level": 3,
        "state": "VERIFIED",
        "finished_at": START + timedelta(seconds=offset + 10),
        "human_interventions": 0,
        "rollbacks": 0,
        "page_decisions": 0,
    }
    values.update(overrides)
    return IncidentKpiRow(**values)


def test_compute_automation_kpi() -> None:
    kpi = compute(
        [
            row(10),
            row(20, level=0, state="PAGED", finished_at=START + timedelta(seconds=40), page_decisions=1),
            row(30, level=None, state=None, finished_at=None, first_alert_at=None),
        ]
    )

    assert kpi.incidents == 3
    assert kpi.auto_verified == 1
    assert kpi.paged == 1
    assert kpi.human_calls == 1
    assert kpi.auto_resolution_rate == 1 / 3
    assert kpi.mean_mttd_seconds == 15
    assert kpi.mean_mttr_seconds == 15


def test_compute_counts_human_interventions_and_rollbacks() -> None:
    kpi = compute([row(10, human_interventions=2, rollbacks=1)])
    assert kpi.human_interventions == 2
    assert kpi.rollbacks == 1


def test_compute_empty() -> None:
    kpi = compute([])
    assert kpi.incidents == 0
    assert kpi.auto_resolution_rate == 0
    assert kpi.mean_mttd_seconds is None
    assert kpi.mean_mttr_seconds is None
