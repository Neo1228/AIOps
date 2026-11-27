from __future__ import annotations

import pytest

from aiops_experiments.loadgen.domain.schedule import LoadSchedule, Window


def test_send_offsets_follow_fixed_rps_when_schedule_built() -> None:
    schedule = LoadSchedule.from_durations(4.0, [1.0, 1.0])

    assert list(schedule.send_offsets()) == [i / 4 for i in range(8)]
    assert schedule.request_count() == 8


def test_send_offsets_exclude_duration_end_when_rate_is_fractional() -> None:
    schedule = LoadSchedule.from_durations(0.5, [5.0])

    assert list(schedule.send_offsets()) == [0.0, 2.0, 4.0]


def test_windows_use_neutral_sequential_ids_when_built_from_durations() -> None:
    schedule = LoadSchedule.from_durations(1.0, [20, 10, 20, 10, 20])

    assert [window.window_id for window in schedule.windows] == ["w1", "w2", "w3", "w4", "w5"]
    assert schedule.windows[2] == Window("w3", 30.0, 50.0)
    assert schedule.duration_seconds == 80.0


@pytest.mark.parametrize(
    ("offset", "expected"),
    [(0.0, "w1"), (19.999, "w1"), (20.0, "w2"), (29.5, "w2"), (30.0, "w3"), (79.9, "w5")],
)
def test_window_at_maps_offset_to_half_open_window(offset: float, expected: str) -> None:
    schedule = LoadSchedule.from_durations(1.0, [20, 10, 20, 10, 20])

    assert schedule.window_at(offset).window_id == expected


def test_window_at_rejects_offset_outside_schedule() -> None:
    schedule = LoadSchedule.from_durations(1.0, [10])

    with pytest.raises(ValueError):
        schedule.window_at(10.0)


@pytest.mark.parametrize("durations", [[], [10, 0], [-1]])
def test_from_durations_rejects_invalid_durations(durations: list[float]) -> None:
    with pytest.raises(ValueError):
        LoadSchedule.from_durations(1.0, durations)


def test_schedule_rejects_gap_between_windows() -> None:
    with pytest.raises(ValueError):
        LoadSchedule(1.0, (Window("w1", 0, 10), Window("w2", 11, 20)))


def test_schedule_rejects_non_positive_rps() -> None:
    with pytest.raises(ValueError):
        LoadSchedule.from_durations(0.0, [10])
