import json
from pathlib import Path

import pytest

from incident_intelligence.ingestion.domain.log_line import parse_timestamp

VECTORS = json.loads(
    (Path(__file__).resolve().parents[2] / "contracts/fixtures/iso8601-timestamps.json").read_text(
        encoding="utf-8"
    )
)


@pytest.mark.parametrize("vector", VECTORS["valid"], ids=lambda vector: vector["input"])
def test_parse_timestamp_follows_shared_vectors(vector):
    assert parse_timestamp(vector["input"]).isoformat(timespec="microseconds") == vector["expected"]


@pytest.mark.parametrize("text", VECTORS["invalid"])
def test_parse_timestamp_rejects_invalid_text(text):
    with pytest.raises(ValueError):
        parse_timestamp(text)
