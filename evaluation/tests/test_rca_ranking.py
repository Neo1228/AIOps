"""외부 데이터셋 근본 원인 순위 평가: 정답 TSV·순위 JSONL 읽기, Top-k·MRR·Coverage, 구간, CLI."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from aiops_evaluation.adapters import cli
from aiops_evaluation.adapters.rca_files import read_rca_labels, read_rca_predictions
from aiops_evaluation.application.evaluate_rca import evaluate_rca, nearest_rank
from aiops_evaluation.domain.rca_ranking import (
    RcaLabel,
    RcaPrediction,
    RcaRankingError,
    paired_difference,
    rank_of,
    wilson,
)
from aiops_evaluation.domain.split import SplitSelection

HEADER = "case_id\tsuite\tsystem\tfault\troot_cause_service\trepetition\tinject_time\tsplit\n"


def label(
    case_id: str, service: str = "a", fault: str = "cpu", split: str = "train", system: str = "ob"
) -> RcaLabel:
    return RcaLabel(case_id, "RE1", system, fault, service, 1, split)


def prediction(
    case_id: str, ranking: list[str], *, abstained: bool = False, method: str = "m"
) -> RcaPrediction:
    return RcaPrediction(case_id, method, "windowed", tuple(ranking), abstained, 10.0, 8.0)


def test_rank_of_is_none_when_abstained_or_missing():
    assert rank_of(prediction("c1", ["x", "a"]), label("c1")) == 2
    assert rank_of(prediction("c1", ["x"]), label("c1")) is None
    assert rank_of(prediction("c1", ["a"], abstained=True), label("c1")) is None


def test_scores_count_abstained_cases_in_denominator():
    labels = {f"c{i}": label(f"c{i}") for i in range(4)}
    predictions = [
        prediction("c0", ["a"]),
        prediction("c1", ["x", "a"]),
        prediction("c2", ["x", "y", "z", "q", "a"]),
        prediction("c3", [], abstained=True),
    ]
    overall = evaluate_rca(predictions, labels)["methods"]["m@windowed"]["overall"]
    assert overall["cases"] == 4 and overall["answered"] == 3
    assert overall["coverage"] == 0.75
    assert overall["top1"]["hits"] == 1 and overall["top3"]["hits"] == 2 and overall["top5"]["hits"] == 3
    assert overall["mrr"] == round((1 + 1 / 2 + 1 / 5) / 4, 4)
    assert overall["avg5"] == round((1 + 2 + 2 + 2 + 3) / 20, 4)
    assert overall["selective_top1"] == round(1 / 3, 4)


def test_split_selection_and_groupings():
    labels = {
        "t": label("t", split="train", fault="cpu", system="ob"),
        "e": label("e", split="eval", fault="loss", system="tt"),
    }
    predictions = [prediction("t", ["a"]), prediction("e", ["x"])]
    evaluation = evaluate_rca(predictions, labels, SplitSelection.EVAL)["methods"]["m@windowed"]
    assert evaluation["overall"]["cases"] == 1 and evaluation["overall"]["top1"]["hits"] == 0
    everything = evaluate_rca(predictions, labels)["methods"]["m@windowed"]
    assert set(everything["by_fault"]) == {"cpu", "loss"} and set(everything["by_system"]) == {"ob", "tt"}


def test_unlabelled_and_duplicate_predictions():
    labels = {"c": label("c")}
    report = evaluate_rca([prediction("c", ["a"]), prediction("zzz", ["a"])], labels)
    assert report["unlabelled_cases"] == 1
    with pytest.raises(RcaRankingError, match="duplicate"):
        evaluate_rca([prediction("c", ["a"]), prediction("c", ["a"])], labels)


def test_wilson_and_nearest_rank_and_paired_difference():
    interval = wilson(5, 10)
    assert interval.rate == 0.5 and 0.23 < interval.low < 0.25 and 0.75 < interval.high < 0.77
    assert wilson(0, 0).rate is None
    assert nearest_rank([1, 2, 3, 4, 5, 6, 7, 8, 9, 10], 95) == 10
    assert nearest_rank([1, 2, 3, 4], 50) == 2
    assert nearest_rank([], 50) is None
    mean, low, high = paired_difference([1, 1, 1, 1], [None, None, None, None])  # type: ignore[misc]
    assert mean == 1.0 and low == 1.0 and high == 1.0


def test_paired_report_against_reference():
    labels = {f"c{i}": label(f"c{i}") for i in range(10)}
    good = [prediction(f"c{i}", ["a"], method="good") for i in range(10)]
    bad = [prediction(f"c{i}", ["x"], method="bad") for i in range(10)]
    report = evaluate_rca(good + bad, labels, reference="bad@windowed")
    difference = report["paired"]["methods"]["good@windowed"]["difference_vs_reference_mean_low_high"]["top1"]
    assert difference == (1.0, 1.0, 1.0)


def test_file_readers_validate_input(tmp_path: Path):
    labels_path = tmp_path / "labels.tsv"
    labels_path.write_text(HEADER + "c1\tRE1\tob\tcpu\tadservice\t2\t1685202688\ttrain\n")
    assert read_rca_labels(labels_path)["c1"].root_cause_service == "adservice"
    labels_path.write_text("case_id\tsuite\n")
    with pytest.raises(RcaRankingError, match="missing columns"):
        read_rca_labels(labels_path)
    rankings = tmp_path / "r.jsonl"
    rankings.write_text(
        json.dumps({"case_id": "c1", "method": "m", "mode": "w", "ranking": "a", "abstained": False})
    )
    with pytest.raises(RcaRankingError, match="ranking"):
        list(read_rca_predictions(rankings))
    rankings.write_text("{bad")
    with pytest.raises(RcaRankingError, match="invalid JSON"):
        list(read_rca_predictions(rankings))


def test_cli_writes_report_and_rejects_missing_labels(tmp_path: Path, capsys):
    labels_path = tmp_path / "labels.tsv"
    labels_path.write_text(HEADER + "c1\tRE1\tob\tcpu\tadservice\t2\t1685202688\ttrain\n")
    rankings = tmp_path / "r.jsonl"
    rankings.write_text(
        json.dumps(
            {
                "case_id": "c1",
                "method": "m",
                "mode": "windowed",
                "ranking": ["adservice"],
                "abstained": False,
                "total_ms": 5,
            }
        )
        + "\n"
    )
    out = tmp_path / "report.json"
    assert (
        cli.main(["--rca-rankings", str(rankings), "--rca-labels", str(labels_path), "--out", str(out)]) == 0
    )
    report = json.loads(out.read_text())
    assert report["methods"]["m@windowed"]["overall"]["top1"]["hits"] == 1
    assert report["methods"]["m@windowed"]["latency_ms"]["p50"] == 5.0
    capsys.readouterr()
    assert cli.main(["--rca-rankings", str(rankings)]) == cli.EXIT_INPUT_ERROR
