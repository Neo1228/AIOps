from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path

import pytest
from conftest import BASE, truth_document

from aiops_evaluation.adapters.ground_truth_json import parse_run_truth, read_ground_truth_dir
from aiops_evaluation.domain.ground_truth import NOISE, POLICY
from aiops_evaluation.domain.split import Split, SplitSelection, split_of


def test_label_at_returns_cause_when_inside_window_or_grace() -> None:
    truth = parse_run_truth(truth_document("r-1", "S06", 15000, BASE))

    assert truth.label_at(BASE + timedelta(seconds=19)) == NOISE
    assert truth.label_at(BASE + timedelta(seconds=20)) == "S06"
    assert truth.label_at(BASE + timedelta(seconds=60 + 29)) == "S06"
    assert truth.label_at(BASE + timedelta(seconds=60 + 30)) == NOISE
    assert truth.label_at(BASE + timedelta(seconds=60 + 10), grace_seconds=0) == NOISE


@pytest.mark.parametrize("scenario_id", ["S01", "S02"])
def test_label_at_returns_policy_when_scenario_is_policy_rejection(scenario_id: str) -> None:
    truth = parse_run_truth(truth_document("r-1", scenario_id, 0.5, BASE))

    assert truth.label_at(BASE + timedelta(seconds=30)) == POLICY
    assert truth.label_at(BASE + timedelta(seconds=5)) == NOISE


def test_parse_run_truth_uses_recorded_phase_start_when_event_exists() -> None:
    document = truth_document("r-1", "S03", 10, BASE)
    document["events"][1]["at"] = (BASE + timedelta(seconds=21.5)).isoformat()

    truth = parse_run_truth(document)

    assert truth.inject_started_at == BASE + timedelta(seconds=21.5)


def test_parse_run_truth_falls_back_to_planned_offsets_when_events_missing() -> None:
    document = truth_document("r-1", "S03", 10, BASE)
    document["events"] = []

    truth = parse_run_truth(document)

    assert truth.remove_started_at == BASE + timedelta(seconds=60)


def test_split_of_separates_conditions_when_params_differ() -> None:
    base = parse_run_truth(truth_document("r-1", "S01", 0.5, BASE))
    variant = parse_run_truth(truth_document("r-2", "S01", 0.3, BASE))
    unknown = parse_run_truth(truth_document("r-3", "S06", 9000, BASE))

    assert base.condition_key() == "S01 request.invalid-payload:ratio=0.5"
    assert split_of(base.condition_key()) is Split.TRAIN
    assert split_of(variant.condition_key()) is Split.EVAL
    assert split_of(unknown.condition_key()) is Split.UNASSIGNED
    assert not SplitSelection.TRAIN.includes(Split.UNASSIGNED)
    assert SplitSelection.ALL.includes(Split.UNASSIGNED)


def test_invalid_reason_reports_cause_when_run_failed_or_unverified() -> None:
    failed = parse_run_truth(truth_document("r-1", "S03", 10, BASE, status="failed"))
    unverified = parse_run_truth(truth_document("r-2", "S03", 10, BASE, cleanup_verified=False))

    assert failed.invalid_reason() == "status=failed"
    assert unverified.invalid_reason() == "cleanup_verified=false"


def test_read_ground_truth_dir_marks_run_unusable_when_not_started(tmp_path: Path) -> None:
    (tmp_path / "r-1.json").write_text(json.dumps(truth_document("r-1", "S03", 10, BASE)))
    (tmp_path / "r-2.json").write_text(json.dumps({"run_id": "r-2", "status": "failed", "error": "setup"}))

    truths, unusable = read_ground_truth_dir(tmp_path)

    assert list(truths) == ["r-1"]
    assert unusable == {"r-2": "status=failed (not started)"}
