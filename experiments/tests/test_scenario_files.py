from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from aiops_experiments.loadgen.adapters.chat_api import DEFAULT_TIMEOUT_SECONDS
from aiops_experiments.runner.adapters.cli import ground_truth_header
from aiops_experiments.runner.adapters.configuration_changes import check_configuration_changes
from aiops_experiments.runner.adapters.injectors import check_mechanisms
from aiops_experiments.runner.adapters.preconditions import DB_MAX_POOL_SIZE, check_preconditions
from aiops_experiments.runner.adapters.scenario_toml import load_scenario

SCENARIO_DIR = Path(__file__).resolve().parents[2] / "evaluation" / "scenarios"
SCENARIO_FILES = sorted(SCENARIO_DIR.glob("*.toml"))
USAGE_SERVICE_CONFIG = (
    Path(__file__).resolve().parents[2]
    / "target-system/services/usage-service/src/main/resources/application.yml"
)


# 시나리오별 기본 조건 파일. 같은 ID의 나머지 파일은 파라미터 변형 (docs/guides/evaluation.md 학습·평가 분리)
BASE_FILES = {
    "S01": "S01-invalid-input.toml",
    "S02": "S02-quota-exceeded.toml",
    "S03": "S03-db-connection-pool-exhaustion.toml",
    "S06": "S06-provider-latency.toml",
    "S10": "S10-config-change.toml",
}


def test_scenario_directory_has_phase1_definitions() -> None:
    assert {path.name.split("-")[0] for path in SCENARIO_FILES} >= set(BASE_FILES)
    assert all((SCENARIO_DIR / name).is_file() for name in BASE_FILES.values())


@pytest.mark.parametrize("path", SCENARIO_FILES, ids=lambda path: path.name)
def test_scenario_file_parses_with_id_matching_file_name(path: Path) -> None:
    scenario = load_scenario(path)

    assert path.name.startswith(f"{scenario.scenario_id}-")


@pytest.mark.parametrize("path", SCENARIO_FILES, ids=lambda path: path.name)
def test_runnable_scenarios_pass_mechanism_check(path: Path) -> None:
    scenario = load_scenario(path)

    check_mechanisms(scenario.injections)
    check_preconditions(scenario.preconditions, scenario.injections)
    check_configuration_changes(scenario.injections, scenario.decoys, scenario.preconditions)


def test_variant_files_share_mechanism_with_base_and_differ_in_params() -> None:
    for scenario_id, base_name in BASE_FILES.items():
        base = load_scenario(SCENARIO_DIR / base_name)
        for path in SCENARIO_DIR.glob(f"{scenario_id}-*.toml"):
            variant = load_scenario(path)
            if path.name == base_name:
                continue
            assert [i.mechanism for i in variant.injections] == [i.mechanism for i in base.injections]
            assert [dict(i.params) for i in variant.injections] != [dict(i.params) for i in base.injections]
            assert variant.expected_root_cause == base.expected_root_cause


def test_connection_hold_scenario_holds_whole_usage_service_pool() -> None:
    path = SCENARIO_DIR / BASE_FILES["S03"]
    pool_size = re.search(r"^\s*db-max-pool-size:\s*(\d+)", USAGE_SERVICE_CONFIG.read_text(), re.MULTILINE)

    (injection,) = load_scenario(path).injections

    assert pool_size is not None
    assert injection.mechanism == "db.connection-hold"
    assert injection.params == {"connections": int(pool_size.group(1))}


def test_ground_truth_header_serializes_scenario_plan(tmp_path: Path) -> None:
    path = SCENARIO_DIR / BASE_FILES["S06"]
    scenario = load_scenario(path).with_overrides(phase_seconds=20)

    header = ground_truth_header(scenario, path, "r-20261127-0001", tmp_path)

    json.dumps(header)
    assert [p["start_offset_seconds"] for p in header["phases"]] == [0, 20, 40, 60, 80]
    assert header["window_phases"]["w3"] == ["inject"] and len(header["window_phases"]) == 10
    assert header["load"]["client_timeout_seconds"] == DEFAULT_TIMEOUT_SECONDS


@pytest.mark.parametrize(("suffix", "pool_size"), [("pool6", 6), ("pool16", 16)])
def test_pool_size_variants_set_pool_and_hold_whole_pool(suffix: str, pool_size: int) -> None:
    scenario = load_scenario(SCENARIO_DIR / f"S03-db-connection-pool-exhaustion-{suffix}.toml")

    (precondition,) = scenario.preconditions
    (injection,) = scenario.injections
    assert precondition.mechanism == "ssm.parameter"
    assert precondition.params == {"name": DB_MAX_POOL_SIZE, "value": str(pool_size)}
    assert injection.params == {"connections": pool_size}


def test_base_files_have_no_preconditions() -> None:
    assert all(not load_scenario(SCENARIO_DIR / name).preconditions for name in BASE_FILES.values())


def test_config_change_scenarios_pair_one_cause_with_decoys_before_after_and_on_same_service() -> None:
    for path in SCENARIO_DIR.glob("S10-*.toml"):
        scenario = load_scenario(path)
        (cause,) = [i for i in scenario.injections if i.mechanism == "config.parameter"]
        (hold,) = [i for i in scenario.injections if i.mechanism == "db.connection-hold"]
        assert cause.params["name"] == DB_MAX_POOL_SIZE and hold.params["connections"] == int(
            cause.params["value"]
        )
        assert len(scenario.decoys) >= 3  # Top-3 기준선 판별에 원인 외 후보 3개 이상
        assert any(
            "/usage-service/" in str(d.params["name"]) for d in scenario.decoys
        )  # 같은 서비스 무관 변경
        assert any(d.offset_max_seconds < 0 for d in scenario.decoys)  # 원인 전
        assert any(d.offset_min_seconds > 0 for d in scenario.decoys)  # 원인 뒤
        assert all(d.offset_max_seconds < 2.0 for d in scenario.decoys)  # 장애 시작(풀 반영 + timeout 2s) 전
        # 확인 실행(PHASE_SECONDS=20) 허용
        scenario.with_overrides(phase_seconds=20)
