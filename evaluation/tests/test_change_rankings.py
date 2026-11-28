"""변경 추적 평가: 정답 원인 변경, 변경 후보 순위 읽기·계약, Top-1·Top-3 채점."""

from __future__ import annotations

import json
import tomllib
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from conftest import BASE, PHASE_SECONDS, iso, truth_document

from aiops_evaluation.adapters import cli
from aiops_evaluation.adapters.change_rankings_jsonl import REQUIRED_FIELDS, parse_change_ranking
from aiops_evaluation.adapters.ground_truth_json import parse_run_truth
from aiops_evaluation.application.evaluate_changes import (
    AFTER_FAULT_INTERVAL,
    BEFORE_CAUSAL_CHANGE,
    NO_CAUSAL_CHANGE,
    OUTSIDE_SPLIT,
    evaluate_change_rankings,
)
from aiops_evaluation.domain.change_ranking import ChangeRankingError
from aiops_evaluation.domain.split import Split, SplitSelection, split_of

ROOT = Path(__file__).resolve().parents[2]
SCHEMA = json.loads(
    (ROOT / "contracts/events/change-ranking-export.v1.schema.json").read_text(encoding="utf-8")
)
SCENARIO_DIR = ROOT / "evaluation" / "scenarios"
POOL = "/aiops/target/usage-service/db-max-pool-size"
LLM_TIMEOUT = "/aiops/target/llm-gateway/llm-provider-read-timeout"
INJECT_AT = BASE + timedelta(seconds=PHASE_SECONDS)
REMOVE_AT = BASE + timedelta(seconds=3 * PHASE_SECONDS)


def s10_truth(run_id: str, scenario_file: str, started_at=BASE, *, version: int = 26) -> dict[str, Any]:
    """S10 시나리오 파일의 주입·무관 변경 + 원인 변경 적용 사건(실행기 기록 형식)."""
    scenario = tomllib.loads((SCENARIO_DIR / scenario_file).read_text(encoding="utf-8"))
    document = truth_document(run_id, "S03", 2, started_at)
    inject_at = started_at + timedelta(seconds=PHASE_SECONDS)
    document["scenario_id"] = "S10"
    document["injections"] = [{**item, "ttl_seconds": 70} for item in scenario["injections"]]
    document["decoys"] = [
        {
            "mechanism": d["mechanism"],
            "offset_min_seconds": float(d["offset_min_seconds"]),
            "offset_max_seconds": float(d["offset_max_seconds"]),
            "offset_seconds": float(d["offset_min_seconds"]),
            "params": d["params"],
        }
        for d in scenario["decoys"]
    ]
    document["events"].append(
        {
            "at": iso(inject_at),
            "event": "injection_applied",
            "mechanism": "config.parameter",
            "response": {
                "name": POOL,
                "value": "2",
                "original_value": "10",
                "version": version,
                "changed_at": iso(inject_at + timedelta(milliseconds=200)),
            },
        }
    )
    return document


def candidate(rank: int, key: str, version: int | None, changed_at) -> dict[str, Any]:
    return {
        "rank": rank,
        "kind": "ssm-parameter",
        "target_service": key.split("/")[3],
        "key": key,
        "version": version,
        "previous_value": "10",
        "new_value": "2",
        "changed_at": iso(changed_at),
        "lead_seconds": 1.0,
        "match": "NONE",
    }


def ranking_line(
    run_id: str, incident_id: str, started_at, candidates: list[dict[str, Any]], method: str = "b1"
) -> dict[str, Any]:
    return {
        "run_id": run_id,
        "incident_id": incident_id,
        "method": method,
        "incident_started_at": iso(started_at),
        "window_seconds": 300,
        "root_cause_candidate": None,
        "trace_path_services": [],
        "candidates": candidates,
        "processing_ms": 0.5,
    }


CAUSE_AT = INJECT_AT + timedelta(milliseconds=200)
DECOY_AT = INJECT_AT + timedelta(seconds=1)
CAUSE = candidate(1, POOL, 26, CAUSE_AT)
DECOYS = [candidate(i, LLM_TIMEOUT, i, DECOY_AT) for i in range(1, 4)]


def _ranked(*items: dict[str, Any]) -> list[dict[str, Any]]:
    return [{**item, "rank": rank} for rank, item in enumerate(items, start=1)]


def test_parse_run_truth_reads_causal_change_and_decoy_condition() -> None:
    truth = parse_run_truth(s10_truth("r-1", "S10-config-change.toml"))

    assert truth.causal_change is not None
    assert (truth.causal_change.key, truth.causal_change.version) == (POOL, 26)
    assert truth.causal_change.changed_at == CAUSE_AT
    assert split_of(truth.condition_key()) is Split.TRAIN
    assert (
        split_of(parse_run_truth(s10_truth("r-2", "S10-config-change-pool3.toml")).condition_key())
        is Split.EVAL
    )
    assert (
        "decoy:config.parameter:name=/aiops/target/usage-service/reservation-ttl,"
        "offset_max_seconds=1.8,offset_min_seconds=-4,value=6m" in truth.condition_key()
    )


def test_runs_without_config_change_have_no_causal_change() -> None:
    assert parse_run_truth(truth_document("r-1", "S03", 10, BASE)).causal_change is None


def test_evaluate_scores_top1_and_top3_per_incident_and_first_incident_per_run() -> None:
    truths = {
        "r-1": parse_run_truth(s10_truth("r-1", "S10-config-change.toml")),
        "r-2": parse_run_truth(s10_truth("r-2", "S10-config-change.toml", BASE + timedelta(hours=1))),
    }
    later = timedelta(hours=1)
    rankings = [
        parse_change_ranking(
            ranking_line("r-1", "i-1", INJECT_AT + timedelta(seconds=5), _ranked(CAUSE, *DECOYS))
        ),
        parse_change_ranking(
            ranking_line("r-1", "i-2", INJECT_AT + timedelta(seconds=9), _ranked(*DECOYS[:2], CAUSE))
        ),
        parse_change_ranking(
            ranking_line(
                "r-2",
                "i-3",
                INJECT_AT + later + timedelta(seconds=5),
                _ranked(*DECOYS, {**CAUSE, "changed_at": iso(CAUSE_AT + later)}),
            )
        ),
    ]

    report = evaluate_change_rankings(rankings, truths, SplitSelection.TRAIN)

    assert report.method == "b1" and report.incidents == 3 and report.scored_runs == ("r-1", "r-2")
    top1, top3 = report.top_k
    assert (top1.hits, top1.total, top1.accuracy) == (1, 3, 0.3333)
    assert (top3.hits, top3.accuracy) == (2, 0.6667)
    run_top1, run_top3 = report.run_top_k
    assert (run_top1.hits, run_top1.total, run_top3.hits) == (1, 2, 1)
    assert report.cause_ranks == {"1": 1, "3": 1, "4": 1}
    assert report.window_seconds == 300 and report.mean_candidates == pytest.approx(3.667, abs=1e-3)


def test_evaluate_excludes_incidents_outside_fault_interval_and_counts_missing_cause_as_failure() -> None:
    truths = {"r-1": parse_run_truth(s10_truth("r-1", "S10-config-change.toml"))}
    rankings = [
        parse_change_ranking(
            ranking_line("r-1", "before", INJECT_AT - timedelta(seconds=5), _ranked(*DECOYS))
        ),
        parse_change_ranking(ranking_line("r-1", "after", REMOVE_AT + timedelta(seconds=31), _ranked(CAUSE))),
        parse_change_ranking(
            ranking_line("r-1", "absent", INJECT_AT + timedelta(seconds=5), _ranked(*DECOYS))
        ),
    ]

    report = evaluate_change_rankings(rankings, truths)

    assert report.unscored_incidents == {AFTER_FAULT_INTERVAL: 1, BEFORE_CAUSAL_CHANGE: 1}
    assert report.incidents == 1 and report.cause_ranks == {"absent": 1}
    assert report.top_k[1].accuracy == 0.0


def test_evaluate_matches_cause_by_version_not_by_key_alone() -> None:
    truths = {"r-1": parse_run_truth(s10_truth("r-1", "S10-config-change.toml", version=26))}
    previous_run_restore = candidate(1, POOL, 25, CAUSE_AT - timedelta(minutes=3))
    line = ranking_line("r-1", "i-1", INJECT_AT + timedelta(seconds=5), _ranked(previous_run_restore, CAUSE))

    report = evaluate_change_rankings([parse_change_ranking(line)], truths)

    assert report.cause_ranks == {"2": 1}


def test_evaluate_reports_runs_without_scored_incident_and_split_filter() -> None:
    truths = {
        "r-1": parse_run_truth(s10_truth("r-1", "S10-config-change.toml")),
        "r-eval": parse_run_truth(s10_truth("r-eval", "S10-config-change-pool3.toml")),
        "r-s03": parse_run_truth(truth_document("r-s03", "S03", 10, BASE)),
    }
    rankings = [
        parse_change_ranking(ranking_line("r-eval", "i-1", INJECT_AT + timedelta(seconds=5), _ranked(CAUSE))),
        parse_change_ranking(ranking_line("r-s03", "i-2", INJECT_AT + timedelta(seconds=5), [])),
    ]

    train = evaluate_change_rankings(rankings, truths, SplitSelection.TRAIN)
    everything = evaluate_change_rankings(rankings, truths, SplitSelection.ALL)

    assert train.runs_without_scored_incident == ("r-1",) and train.unscored_incidents == {
        NO_CAUSAL_CHANGE: 1,
        OUTSIDE_SPLIT: 1,
    }
    assert everything.unscored_incidents == {NO_CAUSAL_CHANGE: 1}
    assert everything.runs_without_scored_incident == ("r-1",) and everything.top_k[0].accuracy == 1.0


def test_evaluate_rejects_mixed_methods() -> None:
    lines = [
        ranking_line("r-1", "i-1", INJECT_AT, [], method="b0"),
        ranking_line("r-1", "i-2", INJECT_AT, [], method="b1"),
    ]
    with pytest.raises(ChangeRankingError, match="mix methods"):
        evaluate_change_rankings([parse_change_ranking(line) for line in lines], {})


def test_reader_rejects_ranks_out_of_order_and_missing_fields() -> None:
    with pytest.raises(ChangeRankingError, match="ranks must be 1..N"):
        parse_change_ranking(ranking_line("r-1", "i-1", INJECT_AT, [CAUSE, CAUSE]))
    with pytest.raises(ChangeRankingError, match="missing fields"):
        parse_change_ranking({"run_id": "r-1"})


def test_reader_required_fields_match_contract_in_order() -> None:
    assert list(REQUIRED_FIELDS) == SCHEMA["required"] == list(SCHEMA["properties"])


@pytest.mark.parametrize("example", SCHEMA["examples"])
def test_contract_examples_parse(example: dict[str, Any]) -> None:
    ranking = parse_change_ranking(example)

    assert ranking.candidates[0].rank == 1 and ranking.method in SCHEMA["properties"]["method"]["enum"]


def test_cli_writes_change_ranking_report(tmp_path: Path, capsys) -> None:
    truth_dir = tmp_path / "ground-truth"
    truth_dir.mkdir()
    (truth_dir / "r-1.json").write_text(json.dumps(s10_truth("r-1", "S10-config-change.toml")))
    rankings = tmp_path / "rankings.jsonl"
    line = ranking_line("r-1", "i-1", INJECT_AT + timedelta(seconds=5), _ranked(*DECOYS, CAUSE))
    rankings.write_text(json.dumps(line) + "\n")
    out = tmp_path / "report.json"

    code = cli.main(
        [
            "--change-rankings",
            str(rankings),
            "--ground-truth-dir",
            str(truth_dir),
            "--split",
            "train",
            "--out",
            str(out),
        ]
    )

    report = json.loads(out.read_text())
    assert code == 0 and report["incidents"] == 1
    assert [score["accuracy"] for score in report["top_k"]] == [0.0, 0.0]
    assert report["cause_ranks"] == {"4": 1}
    assert json.loads(capsys.readouterr().out) == report


def test_cli_requires_exactly_one_input(tmp_path: Path) -> None:
    with pytest.raises(SystemExit):
        cli.parse_args(["--judgments", "a.jsonl", "--change-rankings", "b.jsonl"])
    with pytest.raises(SystemExit):
        cli.parse_args([])
