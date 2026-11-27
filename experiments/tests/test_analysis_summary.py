from __future__ import annotations

import json
from pathlib import Path

from aiops_experiments.analysis.summary import (
    LoadRecord,
    Phase,
    aggregate_recovery,
    recovery_seconds,
    summarize_phase,
    summarize_run,
)


def record(offset: float, status: int, latency: float = 100.0, code: str | None = None) -> LoadRecord:
    return LoadRecord(offset, status, latency, code)


def test_phase_summary_counts_success_and_error_codes() -> None:
    phase = Phase("inject", 10.0, 20.0)
    records = [
        record(9.9, 201),
        record(10.0, 504, 10_000, "UPSTREAM_TIMEOUT"),
        record(15.0, 201),
        record(20.0, 201),
    ]
    summary = summarize_phase(phase, records)
    assert summary.requests == 2
    assert summary.success_rate == 0.5
    assert summary.error_codes == {"UPSTREAM_TIMEOUT": 1}


def test_recovery_is_time_to_first_success_streak_after_remove() -> None:
    phases = [Phase("hold", 0.0, 10.0), Phase("remove", 10.0, 20.0)]
    records = [record(9.0, 504), record(10.0, 504), record(11.0, 201), record(12.0, 504)]
    records += [record(13.0 + i, 201) for i in range(5)]
    assert recovery_seconds(phases, records) == 3.0


def test_recovery_requires_latency_back_to_baseline_range() -> None:
    phases = [Phase("baseline", 0.0, 10.0), Phase("remove", 10.0, 30.0)]
    records = [record(float(i), 201, 100.0) for i in range(10)]
    records += [record(10.0 + i, 201, 9_000.0) for i in range(5)]
    records += [record(15.0 + i, 201, 120.0) for i in range(5)]
    assert recovery_seconds(phases, records) == 5.0


def test_recovery_is_none_without_streak() -> None:
    phases = [Phase("remove", 0.0, 10.0)]
    assert recovery_seconds(phases, [record(1.0, 201), record(2.0, 504)]) is None


def test_aggregate_recovery_reports_unrecovered_runs(tmp_path: Path) -> None:
    from aiops_experiments.analysis.summary import RunSummary

    runs = [RunSummary("r1", "S06", [], 4.0, True), RunSummary("r2", "S06", [], None, True)]
    assert aggregate_recovery(runs) == {
        "runs": 2,
        "recovered_runs": 1,
        "min_s": 4.0,
        "median_s": 4.0,
        "max_s": 4.0,
    }


def test_summarize_run_joins_observation_and_ground_truth(tmp_path: Path) -> None:
    run_id = "r-20990101-abcd"
    (tmp_path / "evaluation/ground-truth").mkdir(parents=True)
    (tmp_path / f"experiments/runs/{run_id}").mkdir(parents=True)
    ground_truth = {
        "scenario_id": "S06",
        "started_at": "2099-01-01T00:00:00+00:00",
        "cleanup_verified": True,
        "phases": [
            {"phase": "baseline", "start_offset_seconds": 0, "duration_seconds": 10},
            {"phase": "remove", "start_offset_seconds": 10, "duration_seconds": 10},
        ],
    }
    (tmp_path / f"evaluation/ground-truth/{run_id}.json").write_text(json.dumps(ground_truth))
    lines = [
        {"ts": f"2099-01-01T00:00:{second:02d}+00:00", "status": 201, "latency_ms": 100, "error_code": None}
        for second in range(0, 20)
    ]
    (tmp_path / f"experiments/runs/{run_id}/load.jsonl").write_text(
        "\n".join(json.dumps(line) for line in lines)
    )
    summary = summarize_run(run_id, tmp_path)
    assert [p.requests for p in summary.phases] == [10, 10]
    assert summary.recovery_seconds == 0.0
    assert summary.cleanup_verified
