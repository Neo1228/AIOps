from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from aiops_experiments.run_id import RUN_ID_PATTERN, allocate_run_dir, new_run_id

NOW = datetime(2026, 11, 27, 9, 30, tzinfo=UTC)


def test_new_run_id_has_date_and_random_suffix() -> None:
    assert new_run_id(NOW, "7f3a") == "r-20261127-7f3a"
    assert RUN_ID_PATTERN.match(new_run_id(NOW))


def test_new_run_id_rejects_non_hex_token() -> None:
    with pytest.raises(ValueError):
        new_run_id(NOW, "S06x")


def test_allocate_run_dir_creates_new_directory(tmp_path: Path) -> None:
    run_id, run_dir = allocate_run_dir(tmp_path, NOW)

    assert run_dir == tmp_path / run_id
    assert run_dir.is_dir()
