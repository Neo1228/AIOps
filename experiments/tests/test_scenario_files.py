from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from aiops_experiments.runner.adapters.cli import ground_truth_header
from aiops_experiments.runner.adapters.injectors import check_mechanisms
from aiops_experiments.runner.adapters.scenario_toml import load_scenario

SCENARIO_DIR = Path(__file__).resolve().parents[2] / "evaluation" / "scenarios"
SCENARIO_FILES = sorted(SCENARIO_DIR.glob("*.toml"))
USAGE_SERVICE_CONFIG = (
    Path(__file__).resolve().parents[2]
    / "target-system/services/usage-service/src/main/resources/application.yml"
)


def test_scenario_directory_has_phase0_definitions() -> None:
    assert {path.name.split("-")[0] for path in SCENARIO_FILES} >= {"S01", "S03", "S06"}


@pytest.mark.parametrize("path", SCENARIO_FILES, ids=lambda path: path.name)
def test_scenario_file_parses_with_id_matching_file_name(path: Path) -> None:
    scenario = load_scenario(path)

    assert path.name.startswith(f"{scenario.scenario_id}-")


@pytest.mark.parametrize("prefix", ["S01", "S03", "S06"])
def test_runnable_scenarios_pass_mechanism_check(prefix: str) -> None:
    (path,) = SCENARIO_DIR.glob(f"{prefix}-*.toml")

    check_mechanisms(load_scenario(path).injections)


def test_connection_hold_scenario_holds_whole_usage_service_pool() -> None:
    (path,) = SCENARIO_DIR.glob("S03-*.toml")
    pool_size = re.search(r"^\s*db-max-pool-size:\s*(\d+)", USAGE_SERVICE_CONFIG.read_text(), re.MULTILINE)

    (injection,) = load_scenario(path).injections

    assert pool_size is not None
    assert injection.mechanism == "db.connection-hold"
    assert injection.params == {"connections": int(pool_size.group(1))}


def test_ground_truth_header_serializes_scenario_plan(tmp_path: Path) -> None:
    (path,) = SCENARIO_DIR.glob("S06-*.toml")
    scenario = load_scenario(path).with_overrides(phase_seconds=20)

    header = ground_truth_header(scenario, path, "r-20261127-0001", tmp_path)

    json.dumps(header)
    assert [p["start_offset_seconds"] for p in header["phases"]] == [0, 20, 40, 60, 80]
    assert header["window_phases"]["w3"] == ["inject"] and len(header["window_phases"]) == 10
