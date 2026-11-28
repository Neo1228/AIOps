from __future__ import annotations

import json
from pathlib import Path

import pytest

from aiops_evaluation.adapters.timestamps import parse_timestamp

VECTORS = json.loads(
    (Path(__file__).resolve().parents[2] / "contracts/fixtures/iso8601-timestamps.json").read_text(
        encoding="utf-8"
    )
)


@pytest.mark.parametrize("vector", VECTORS["valid"], ids=lambda vector: vector["input"])
def test_parse_timestamp_follows_shared_vectors(vector: dict[str, str]) -> None:
    assert parse_timestamp(vector["input"]).isoformat(timespec="microseconds") == vector["expected"]


@pytest.mark.parametrize("text", VECTORS["invalid"])
def test_parse_timestamp_rejects_invalid_text(text: str) -> None:
    with pytest.raises(ValueError):
        parse_timestamp(text)
