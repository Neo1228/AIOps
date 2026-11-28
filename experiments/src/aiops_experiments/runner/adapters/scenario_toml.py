"""시나리오 TOML 읽기. 형식: evaluation/scenarios/README.md."""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any

from aiops_experiments.runner.domain.scenario import (
    DEFAULT_TTL_MARGIN_SECONDS,
    DEFAULT_WINDOW_SECONDS,
    Decoy,
    ExpectedRootCause,
    Injection,
    LoadProfile,
    Phase,
    PhaseName,
    Precondition,
    Scenario,
    ScenarioError,
)


def load_scenario(path: Path) -> Scenario:
    try:
        with path.open("rb") as file:
            document = tomllib.load(file)
    except tomllib.TOMLDecodeError as exc:
        raise ScenarioError(f"{path}: invalid TOML: {exc}") from exc
    try:
        return parse_scenario(document)
    except ScenarioError as exc:
        raise ScenarioError(f"{path}: {exc}") from exc
    except (KeyError, TypeError, ValueError) as exc:
        raise ScenarioError(f"{path}: missing or malformed field {exc!r}") from exc


def parse_scenario(document: dict[str, Any]) -> Scenario:
    phases = document["phases"]
    unknown = set(phases) - {name.value for name in PhaseName}
    if unknown:
        raise ScenarioError(f"unknown phases: {sorted(unknown)}")
    load = document["load"]
    cause = document["expected_root_cause"]
    return Scenario(
        scenario_id=str(document["id"]),
        title=str(document["title"]),
        phases=tuple(Phase(name, float(phases[name.value])) for name in PhaseName),
        injections=tuple(
            Injection(str(item["mechanism"]), dict(item.get("params", {}))) for item in document["injections"]
        ),
        load=LoadProfile(
            rps=float(load["rps"]),
            seed=int(load["seed"]),
            invalid_ratio=float(load.get("invalid_ratio", 0.0)),
            window_seconds=float(load.get("window_seconds", DEFAULT_WINDOW_SECONDS)),
        ),
        expected_root_cause=ExpectedRootCause(str(cause["service"]), str(cause["description"])),
        ttl_margin_seconds=int(document.get("ttl_margin_seconds", DEFAULT_TTL_MARGIN_SECONDS)),
        preconditions=tuple(
            Precondition(str(item["mechanism"]), dict(item.get("params", {})))
            for item in document.get("preconditions", [])
        ),
        decoys=tuple(_decoy(item) for item in document.get("decoys", [])),
    )


def _decoy(item: dict[str, Any]) -> Decoy:
    """`offset_seconds`(고정 시각) 또는 `offset_min_seconds`·`offset_max_seconds`(시드 결정 난수 구간)."""
    if "offset_seconds" in item:
        low = high = float(item["offset_seconds"])
    else:
        low, high = float(item["offset_min_seconds"]), float(item["offset_max_seconds"])
    return Decoy(str(item["mechanism"]), low, high, dict(item.get("params", {})))
