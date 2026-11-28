from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path

import pytest
from conftest import BASE, judgment, truth_document

from aiops_evaluation.adapters.ground_truth_json import read_ground_truth_dir, read_invalidated_runs
from aiops_evaluation.adapters.judgments_jsonl import read_judgments
from aiops_evaluation.application.evaluate import EvaluationReport, evaluate
from aiops_evaluation.domain.judgment import JudgmentError
from aiops_evaluation.domain.metrics import LabelledEvent, build_incidents
from aiops_evaluation.domain.split import Split, SplitSelection


def _evaluate(dataset: tuple[Path, Path], selection: SplitSelection) -> EvaluationReport:
    judgments, truth_dir = dataset
    truths, unusable = read_ground_truth_dir(truth_dir)
    return evaluate(read_judgments(judgments), truths, selection, unusable_runs=unusable)


def test_evaluate_labels_events_by_window_when_runs_are_valid(dataset) -> None:
    report = _evaluate(dataset, SplitSelection.ALL)

    assert report.method == "a2"
    assert report.events_by_label == {"NOISE": 1, "POLICY": 3, "S03": 4, "S06": 2}
    assert report.excluded_runs == {"r-f": "cleanup_verified=false"}
    assert report.excluded_events == 1


def test_evaluate_scores_repeat_precision_recall_when_split_is_all(dataset) -> None:
    repeat = _evaluate(dataset, SplitSelection.ALL).repeat

    assert (repeat.true_positive, repeat.false_positive, repeat.false_negative) == (2, 1, 0)
    assert repeat.precision == pytest.approx(2 / 3)
    assert repeat.recall == 1.0
    assert repeat.links == {"S03->S03": 1, "S06->S03": 1, "S06->S06": 1}
    assert repeat.by_cause == {"S03": {"true_positive": 1}, "S06": {"false_positive": 1, "true_positive": 1}}


def test_evaluate_reports_secondary_metrics_when_split_is_all(dataset) -> None:
    report = _evaluate(dataset, SplitSelection.ALL)

    assert report.incidents == 5
    assert (report.false_merge.mixed, report.false_merge.total) == (1, 5)
    assert report.false_merge.mixed_by_error_code == {"UPSTREAM_TIMEOUT": 1}
    assert (report.issue_false_merge.mixed, report.issue_false_merge.total) == (1, 1)
    assert (report.coverage.decided, report.coverage.total) == (9, 10)
    assert report.coverage.deferred_decisions == {"UNDECIDED": 1}
    assert (report.policy.policy_events, report.policy.policy_ignored) == (3, 2)
    assert report.policy.non_policy_ignored == 0
    assert report.policy.policy_cause_incidents == 1
    assert (report.processing_time.p50_ms, report.processing_time.p95_ms) == (5.0, 10.0)
    assert report.llm_tokens == 0


def test_evaluate_scores_only_train_conditions_when_split_is_train(dataset) -> None:
    report = _evaluate(dataset, SplitSelection.TRAIN)

    assert [run.run_id for run in report.scored_runs] == ["r-a", "r-b", "r-c", "r-e"]
    assert (report.repeat.true_positive, report.repeat.false_positive) == (1, 1)
    assert report.repeat.precision == 0.5 and report.repeat.recall == 1.0


def test_evaluate_uses_train_history_when_split_is_eval(dataset) -> None:
    report = _evaluate(dataset, SplitSelection.EVAL)

    assert [run.run_id for run in report.scored_runs] == ["r-d"]
    assert report.scored_runs[0].condition == "S06 provider.latency:latency_ms=12000"
    assert (report.repeat.true_positive, report.repeat.false_positive, report.repeat.false_negative) == (
        1,
        0,
        0,
    )
    assert (report.issue_false_merge.mixed, report.issue_false_merge.total) == (1, 1)


def test_evaluate_counts_missed_repeat_as_false_negative_when_new_is_decided(dataset) -> None:
    judgments, truth_dir = dataset
    lines = judgments.read_text().replace(
        '"decision": "REPEAT", "repeat_of": "iA"', '"decision": "NEW", "repeat_of": null'
    )
    judgments.write_text(lines)

    repeat = _evaluate((judgments, truth_dir), SplitSelection.ALL).repeat

    assert (repeat.true_positive, repeat.false_positive, repeat.false_negative) == (1, 0, 1)
    assert repeat.recall == 0.5


def test_evaluate_rejects_input_when_methods_are_mixed(dataset) -> None:
    judgments, truth_dir = dataset
    judgments.write_text(judgments.read_text().replace('"method": "a2"', '"method": "a1"', 1))

    with pytest.raises(JudgmentError, match="mix methods"):
        _evaluate((judgments, truth_dir), SplitSelection.ALL)


def test_evaluate_lists_runs_without_events_when_no_judgment_matches(dataset) -> None:
    judgments, truth_dir = dataset
    kept = [line for line in judgments.read_text().splitlines() if '"run_id": "r-d"' not in line]
    judgments.write_text("\n".join(kept) + "\n")

    report = _evaluate((judgments, truth_dir), SplitSelection.EVAL)

    assert report.runs_without_events == ("r-d",)
    assert report.conditions == {"S06 provider.latency:latency_ms=12000": {"runs_without_events": 1}}
    assert report.repeat.precision is None and report.coverage.rate is None


def test_evaluate_lists_invalid_runs_when_they_have_no_events(dataset) -> None:
    judgments, truth_dir = dataset
    failed = truth_document("r-g", "S06", 15000, BASE, status="failed")
    (truth_dir / "r-g.json").write_text(json.dumps(failed))
    (truth_dir / "r-h.json").write_text(json.dumps({"run_id": "r-h", "status": "failed"}))

    report = _evaluate((judgments, truth_dir), SplitSelection.ALL)

    assert report.excluded_runs == {
        "r-f": "cleanup_verified=false",
        "r-g": "status=failed",
        "r-h": "status=failed (not started)",
    }


def test_evaluate_counts_unresolved_target_when_repeat_points_outside_judgments(dataset) -> None:
    judgments, truth_dir = dataset
    judgments.write_text(judgments.read_text().replace('"repeat_of": "iB"', '"repeat_of": "missing"'))

    repeat = _evaluate((judgments, truth_dir), SplitSelection.ALL).repeat

    assert repeat.unresolved_targets == 1
    assert repeat.links["S06->UNRESOLVED"] == 1
    assert (repeat.true_positive, repeat.false_positive, repeat.false_negative) == (1, 2, 1)


def test_build_incidents_picks_earliest_label_when_counts_tie(tmp_path) -> None:
    started = BASE
    truth_dir = tmp_path / "gt"
    truth_dir.mkdir()
    (truth_dir / "r-1.json").write_text(json.dumps(truth_document("r-1", "S03", 10, started)))
    records = [
        judgment("n", "r-1", started + timedelta(seconds=5), "NEW", "i1"),
        judgment("c", "r-1", started + timedelta(seconds=30), "ATTACHED", "i1"),
    ]
    path = tmp_path / "j.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in records))

    truths, _ = read_ground_truth_dir(truth_dir)
    incidents = build_incidents(
        LabelledEvent(j, truths["r-1"].label_at(j.observed_at), Split.TRAIN, started)
        for j in read_judgments(path)
    )

    assert incidents["i1"].cause == "NOISE"
    assert incidents["i1"].is_mixed


def test_read_ground_truth_dir_excludes_runs_when_invalidated(tmp_path: Path) -> None:
    truth_dir = tmp_path / "gt"
    truth_dir.mkdir()
    for run_id in ("r-1", "r-2"):
        (truth_dir / f"{run_id}.json").write_text(json.dumps(truth_document(run_id, "S03", 10, BASE)))
    listing = tmp_path / "invalidated-runs.toml"
    listing.write_text('[[runs]]\nrun_id = "r-2"\nreason = "baseline contaminated"\n')

    truths, unusable = read_ground_truth_dir(truth_dir, read_invalidated_runs(listing))

    assert set(truths) == {"r-1"}
    assert unusable == {"r-2": "invalidated: baseline contaminated"}
    assert read_invalidated_runs(tmp_path / "absent.toml") == {}


def test_evaluate_scores_only_scoped_runs_when_run_scope_given(dataset) -> None:
    judgments, truth_dir = dataset
    truths, unusable = read_ground_truth_dir(truth_dir)
    full = evaluate(read_judgments(judgments), truths, SplitSelection.ALL, unusable_runs=unusable)
    scope = {run.run_id for run in full.scored_runs[-1:]}

    scoped = evaluate(
        read_judgments(judgments), truths, SplitSelection.ALL, unusable_runs=unusable, run_scope=scope
    )

    assert {run.run_id for run in scoped.scored_runs} == scope
    assert scoped.incidents <= full.incidents
    assert (
        scoped.repeat.unresolved_targets == full.repeat.unresolved_targets
        or scoped.repeat.unresolved_targets == 0
    )
