from __future__ import annotations

import tomllib

import pytest

from aiops_experiments.runner.adapters.scenario_toml import parse_scenario
from aiops_experiments.runner.domain.scenario import PhaseName, ScenarioError

SCENARIO = """
id = "S99"
title = "test"
[expected_root_cause]
service = "llm-provider"
description = "slow"
[load]
rps = 2.0
seed = 7
[phases]
baseline = 10
inject = 5
hold = 20
remove = 5
recover = 10
[[injections]]
mechanism = "provider.latency"
params = { latency_ms = 15000 }
"""


def _parse(text: str = SCENARIO):
    return parse_scenario(tomllib.loads(text))


def test_parse_scenario_reads_phases_load_and_injections() -> None:
    scenario = _parse()

    assert [phase.name for phase in scenario.phases] == list(PhaseName)
    assert scenario.load.rps == 2.0 and scenario.load.seed == 7 and scenario.load.invalid_ratio == 0.0
    assert scenario.injections[0].mechanism == "provider.latency"
    assert dict(scenario.injections[0].params) == {"latency_ms": 15000}


def test_window_phases_list_phases_overlapping_fixed_length_windows() -> None:
    assert _parse().window_phases() == {
        "w1": ["baseline"],
        "w2": ["inject", "hold"],
        "w3": ["hold"],
        "w4": ["hold", "remove"],
        "w5": ["recover"],
    }


def test_injection_ttl_covers_inject_and_hold_plus_margin() -> None:
    scenario = _parse()

    assert scenario.injection_ttl_seconds() == 5 + 20 + 30
    assert scenario.phase_start_seconds(PhaseName.REMOVE) == 35


def test_load_schedule_uses_fixed_length_windows_independent_of_phases() -> None:
    schedule = _parse(SCENARIO.replace("seed = 7", "seed = 7\nwindow_seconds = 15")).load_schedule()

    assert [(w.window_id, w.start_seconds, w.end_seconds) for w in schedule.windows] == [
        ("w1", 0.0, 15.0),
        ("w2", 15.0, 30.0),
        ("w3", 30.0, 45.0),
        ("w4", 45.0, 50.0),
    ]
    assert schedule.rps == 2.0


def test_scenario_rejects_id_outside_scenario_range() -> None:
    with pytest.raises(ScenarioError):
        _parse(SCENARIO.replace('id = "S99"', 'id = "baseline"'))


def test_with_overrides_replaces_all_phase_durations_and_rps() -> None:
    scenario = _parse().with_overrides(phase_seconds=20, rps=1.0)

    assert {phase.duration_seconds for phase in scenario.phases} == {20}
    assert scenario.load.rps == 1.0
    assert scenario.injection_ttl_seconds() == 70


def test_parse_scenario_rejects_missing_phase() -> None:
    with pytest.raises(KeyError):
        _parse(SCENARIO.replace("hold = 20\n", ""))


def test_parse_scenario_rejects_unknown_phase() -> None:
    with pytest.raises(ScenarioError):
        _parse(SCENARIO.replace("hold = 20", "hold = 20\ncooldown = 5"))


def test_scenario_rejects_ttl_above_provider_limit() -> None:
    with pytest.raises(ScenarioError):
        _parse(SCENARIO.replace("hold = 20", "hold = 1800"))


def test_scenario_rejects_missing_injections() -> None:
    text = SCENARIO.split("[[injections]]")[0].replace('title = "test"', 'title = "test"\ninjections = []')
    with pytest.raises(ScenarioError):
        _parse(text)
