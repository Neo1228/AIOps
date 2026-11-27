"""실험 실행 결과 요약 (평가 영역 도구).

관측 데이터(`experiments/runs/<run_id>/load.jsonl`)와 정답(`evaluation/ground-truth/<run_id>.json`)을 합쳐
단계별 성공률·오류 코드 분포·지연, 장애 해제 후 회복 시간을 계산한다.
정답을 읽으므로 평가 도구 전용. 장애 분석 시스템(intelligence/)에서 사용 금지 (AGENTS.md R4).
"""

from __future__ import annotations

import json
import statistics
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

SUCCESS_STATUS_MIN = 200
SUCCESS_STATUS_MAX = 299


@dataclass(frozen=True)
class LoadRecord:
    offset_seconds: float
    status: int
    latency_ms: float
    error_code: str | None

    @property
    def succeeded(self) -> bool:
        return SUCCESS_STATUS_MIN <= self.status <= SUCCESS_STATUS_MAX


@dataclass(frozen=True)
class Phase:
    name: str
    start: float
    end: float


@dataclass
class PhaseSummary:
    name: str
    requests: int
    success_rate: float
    p50_ms: float | None
    p95_ms: float | None
    error_codes: dict[str, int] = field(default_factory=dict)


@dataclass
class RunSummary:
    run_id: str
    scenario_id: str
    phases: list[PhaseSummary]
    recovery_seconds: float | None
    cleanup_verified: bool


def percentile(values: list[float], q: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, round(q * (len(ordered) - 1))))
    return ordered[index]


def parse_time(value: str) -> datetime:
    return datetime.fromisoformat(value)


def load_records(path: Path, started_at: datetime) -> list[LoadRecord]:
    records: list[LoadRecord] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        raw = json.loads(line)
        offset = (parse_time(raw["ts"]) - started_at).total_seconds()
        records.append(
            LoadRecord(offset, int(raw["status"]), float(raw["latency_ms"]), raw.get("error_code"))
        )
    return sorted(records, key=lambda record: record.offset_seconds)


def phases_from_ground_truth(ground_truth: dict[str, Any]) -> list[Phase]:
    return [
        Phase(
            p["phase"],
            float(p["start_offset_seconds"]),
            float(p["start_offset_seconds"]) + float(p["duration_seconds"]),
        )
        for p in ground_truth["phases"]
    ]


def summarize_phase(phase: Phase, records: list[LoadRecord]) -> PhaseSummary:
    inside = [r for r in records if phase.start <= r.offset_seconds < phase.end]
    latencies = [r.latency_ms for r in inside]
    errors = Counter(r.error_code or str(r.status) for r in inside if not r.succeeded)
    return PhaseSummary(
        name=phase.name,
        requests=len(inside),
        success_rate=round(sum(r.succeeded for r in inside) / len(inside), 3) if inside else 0.0,
        p50_ms=round(statistics.median(latencies), 1) if latencies else None,
        p95_ms=round(p95, 1) if (p95 := percentile(latencies, 0.95)) is not None else None,
        error_codes=dict(errors),
    )


def recovery_seconds(
    phases: list[Phase], records: list[LoadRecord], streak: int = 5, latency_tolerance: float = 1.5
) -> float | None:
    """해제(remove) 시작부터 baseline 범위 복귀까지의 시간.

    복귀 기준: 연속 `streak`건이 성공이고 지연 ≤ baseline p95 × `latency_tolerance`.
    끝까지 기준 미충족이면 None. baseline 구간이 비면 지연 조건 없이 성공만 확인.
    """
    remove = next((p for p in phases if p.name == "remove"), None)
    if remove is None:
        return None
    baseline = next((p for p in phases if p.name == "baseline"), None)
    baseline_latencies = (
        [r.latency_ms for r in records if r.succeeded and baseline.start <= r.offset_seconds < baseline.end]
        if baseline
        else []
    )
    baseline_p95 = percentile(baseline_latencies, 0.95)
    latency_limit = baseline_p95 * latency_tolerance if baseline_p95 is not None else float("inf")
    run: list[LoadRecord] = []
    for record in (r for r in records if r.offset_seconds >= remove.start):
        within = record.succeeded and record.latency_ms <= latency_limit
        run = [*run, record] if within else []
        if len(run) >= streak:
            return round(run[0].offset_seconds - remove.start, 1)
    return None


def summarize_run(run_id: str, root: Path) -> RunSummary:
    ground_truth = json.loads(
        (root / "evaluation/ground-truth" / f"{run_id}.json").read_text(encoding="utf-8")
    )
    started_at = parse_time(ground_truth["started_at"])
    records = load_records(root / "experiments/runs" / run_id / "load.jsonl", started_at)
    phases = phases_from_ground_truth(ground_truth)
    return RunSummary(
        run_id=run_id,
        scenario_id=ground_truth["scenario_id"],
        phases=[summarize_phase(p, records) for p in phases],
        recovery_seconds=recovery_seconds(phases, records),
        cleanup_verified=bool(ground_truth.get("cleanup_verified")),
    )


def aggregate_recovery(summaries: list[RunSummary]) -> dict[str, float | int | None]:
    values = [s.recovery_seconds for s in summaries if s.recovery_seconds is not None]
    return {
        "runs": len(summaries),
        "recovered_runs": len(values),
        "min_s": min(values) if values else None,
        "median_s": round(statistics.median(values), 1) if values else None,
        "max_s": max(values) if values else None,
    }
