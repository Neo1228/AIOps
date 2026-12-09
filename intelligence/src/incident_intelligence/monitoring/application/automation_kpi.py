"""운영 자동화 KPI 집계 (ADR-0060).

Incident 1건당 DB 행을 받아 사람 개입·자동 처리·MTTD·MTTR을 계산한다.
SQL은 adapter가 담당하고, 계산 규칙은 이 모듈에 모아 테스트한다.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from statistics import mean


@dataclass(frozen=True)
class IncidentKpiRow:
    incident_id: str
    detected_at: datetime
    first_alert_at: datetime | None
    level: int | None
    state: str | None
    finished_at: datetime | None
    human_interventions: int
    rollbacks: int
    page_decisions: int


@dataclass(frozen=True)
class AutomationKpi:
    incidents: int
    auto_verified: int
    paged: int
    human_interventions: int
    human_calls: int
    rollbacks: int
    auto_resolution_rate: float
    mean_mttd_seconds: float | None
    mean_mttr_seconds: float | None

    def to_dict(self) -> dict[str, object]:
        return {
            "incidents": self.incidents,
            "auto_verified": self.auto_verified,
            "paged": self.paged,
            "human_interventions": self.human_interventions,
            "human_calls": self.human_calls,
            "rollbacks": self.rollbacks,
            "auto_resolution_rate": round(self.auto_resolution_rate, 4),
            "mean_mttd_seconds": _round(self.mean_mttd_seconds),
            "mean_mttr_seconds": _round(self.mean_mttr_seconds),
        }


def _round(value: float | None) -> float | None:
    return None if value is None else round(value, 3)


def _seconds(later: datetime, earlier: datetime) -> float:
    return (later - earlier).total_seconds()


def compute(rows: list[IncidentKpiRow]) -> AutomationKpi:
    incidents = len(rows)
    auto_verified = sum(1 for row in rows if row.level == 3 and row.state == "VERIFIED")
    paged = sum(1 for row in rows if row.state == "PAGED")
    human_interventions = sum(row.human_interventions for row in rows)
    human_calls = sum(row.page_decisions for row in rows)
    rollbacks = sum(row.rollbacks for row in rows)
    mttd = [
        _seconds(row.detected_at, row.first_alert_at)
        for row in rows
        if row.first_alert_at is not None and row.detected_at >= row.first_alert_at
    ]
    mttr = [
        _seconds(row.finished_at, row.detected_at)
        for row in rows
        if row.finished_at is not None and row.finished_at >= row.detected_at
    ]
    return AutomationKpi(
        incidents=incidents,
        auto_verified=auto_verified,
        paged=paged,
        human_interventions=human_interventions,
        human_calls=human_calls,
        rollbacks=rollbacks,
        auto_resolution_rate=(auto_verified / incidents) if incidents else 0.0,
        mean_mttd_seconds=mean(mttd) if mttd else None,
        mean_mttr_seconds=mean(mttr) if mttr else None,
    )
