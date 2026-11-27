from __future__ import annotations

import pytest

from aiops_experiments.loadgen.domain.workload import (
    INVALID_KINDS,
    MAX_CONTENT_LENGTH,
    MessageMix,
    PayloadKind,
)


def _sequence(seed: int, ratio: float, count: int = 50) -> list[tuple[PayloadKind, str]]:
    mix = MessageMix(seed, ratio)
    return [(payload.kind, payload.content) for payload in (mix.next_payload() for _ in range(count))]


def test_next_payload_repeats_sequence_when_seed_is_same() -> None:
    assert _sequence(7, 0.3) == _sequence(7, 0.3)


def test_next_payload_changes_sequence_when_seed_differs() -> None:
    assert _sequence(7, 0.3) != _sequence(8, 0.3)


def test_next_payload_returns_only_valid_when_ratio_is_zero() -> None:
    assert {kind for kind, _ in _sequence(1, 0.0)} == {PayloadKind.VALID}


def test_next_payload_covers_invalid_kinds_when_ratio_is_one() -> None:
    kinds = {kind for kind, _ in _sequence(1, 1.0, count=200)}

    assert kinds == set(INVALID_KINDS)


def test_invalid_contents_violate_contract_when_kind_is_content_error() -> None:
    contents = {kind: content for kind, content in _sequence(3, 1.0, count=200)}

    assert contents[PayloadKind.EMPTY_CONTENT] == ""
    assert contents[PayloadKind.BLANK_CONTENT].strip() == ""
    assert len(contents[PayloadKind.OVERSIZED_CONTENT]) == MAX_CONTENT_LENGTH + 1


def test_random_stream_is_unchanged_when_ratio_changes_mid_sequence() -> None:
    changed = MessageMix(5, 1.0)
    for _ in range(10):
        changed.next_payload()
    changed.invalid_ratio = 0.0
    baseline = MessageMix(5, 0.0)
    for _ in range(10):
        baseline.next_payload()

    assert [changed.next_payload() for _ in range(5)] == [baseline.next_payload() for _ in range(5)]


@pytest.mark.parametrize("ratio", [-0.1, 1.1])
def test_invalid_ratio_rejects_out_of_range(ratio: float) -> None:
    with pytest.raises(ValueError):
        MessageMix(1, ratio)
