from __future__ import annotations

import json
import tomllib
from datetime import timedelta
from pathlib import Path

import pytest
from conftest import BASE, truth_document

from aiops_evaluation.adapters.ground_truth_json import parse_run_truth, read_ground_truth_dir
from aiops_evaluation.domain.ground_truth import (
    DEFAULT_LABEL_GRACE_SECONDS,
    NOISE,
    POLICY,
    InjectionCondition,
    RunTruth,
)
from aiops_evaluation.domain.split import CONDITION_SPLITS, Split, SplitSelection, split_of

SCENARIO_DIR = Path(__file__).resolve().parents[1] / "scenarios"
POOL_SIZE = "/aiops/target/usage-service/db-max-pool-size"


def test_label_at_returns_cause_when_inside_window_or_grace() -> None:
    truth = parse_run_truth(truth_document("r-1", "S06", 15000, BASE))

    assert truth.label_at(BASE + timedelta(seconds=19)) == NOISE
    assert truth.label_at(BASE + timedelta(seconds=20)) == "S06"
    assert truth.label_at(BASE + timedelta(seconds=60 + 29)) == "S06"
    assert truth.label_at(BASE + timedelta(seconds=60 + 30)) == NOISE
    assert truth.label_at(BASE + timedelta(seconds=60 + 10), grace_seconds=0) == NOISE


def test_label_grace_follows_recorded_load_client_timeout() -> None:
    document = truth_document("r-1", "S06", 15000, BASE)
    document["load"] = {"rps": 1.0, "client_timeout_seconds": 10.0}

    truth = parse_run_truth(document)

    assert truth.label_grace_seconds == 10.0
    assert truth.label_at(BASE + timedelta(seconds=60 + 9)) == "S06"
    assert truth.label_at(BASE + timedelta(seconds=60 + 10)) == NOISE
    assert truth.label_at(BASE + timedelta(seconds=60 + 20), grace_seconds=30) == "S06"


def test_label_grace_defaults_to_pre_recording_timeout_when_not_recorded() -> None:
    document = truth_document("r-1", "S06", 15000, BASE)
    document.pop("load", None)

    assert parse_run_truth(document).label_grace_seconds == DEFAULT_LABEL_GRACE_SECONDS == 30.0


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


def _with_pool_size(document: dict, value: str) -> dict:
    return {
        **document,
        "preconditions": [{"mechanism": "ssm.parameter", "params": {"name": POOL_SIZE, "value": value}}],
    }


def test_condition_key_includes_preconditions_and_separates_pool_size_variants() -> None:
    pool6 = parse_run_truth(_with_pool_size(truth_document("r-1", "S03", 6, BASE), "6"))
    pool16 = parse_run_truth(_with_pool_size(truth_document("r-2", "S03", 16, BASE), "16"))
    hold6_default_pool = parse_run_truth(truth_document("r-3", "S03", 6, BASE))

    assert (
        pool6.condition_key()
        == f"S03 db.connection-hold:connections=6 pre:ssm.parameter:name={POOL_SIZE},value=6"
    )
    assert split_of(pool6.condition_key()) is Split.EVAL
    assert split_of(pool16.condition_key()) is Split.EVAL
    assert split_of(hold6_default_pool.condition_key()) is Split.UNASSIGNED
    assert hold6_default_pool.condition_key() == "S03 db.connection-hold:connections=6"


def _scenario_condition_key(path: Path) -> str:
    document = tomllib.loads(path.read_text(encoding="utf-8"))
    truth = RunTruth(
        run_id="r-0",
        scenario_id=document["id"],
        root_cause_service=document["expected_root_cause"]["service"],
        injections=tuple(
            InjectionCondition(i["mechanism"], i.get("params", {})) for i in document["injections"]
        ),
        started_at=BASE,
        inject_started_at=BASE,
        remove_started_at=BASE,
        status="completed",
        cleanup_verified=True,
        preconditions=tuple(
            InjectionCondition(p["mechanism"], p.get("params", {})) for p in document.get("preconditions", [])
        ),
        decoys=tuple(
            InjectionCondition(
                d["mechanism"],
                {
                    **d.get("params", {}),
                    "offset_min_seconds": float(d["offset_min_seconds"]),
                    "offset_max_seconds": float(d["offset_max_seconds"]),
                },
            )
            for d in document.get("decoys", [])
        ),
    )
    return truth.condition_key()


def test_every_scenario_file_condition_is_assigned_to_a_split() -> None:
    keys = {path.name: _scenario_condition_key(path) for path in sorted(SCENARIO_DIR.glob("*.toml"))}

    assert {name: key for name, key in keys.items() if key not in CONDITION_SPLITS} == {}
    assert set(CONDITION_SPLITS) - set(keys.values()) == set()
