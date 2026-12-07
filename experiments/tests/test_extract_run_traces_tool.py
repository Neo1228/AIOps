from __future__ import annotations

import importlib.util
from datetime import UTC, datetime
from pathlib import Path

TOOL = Path(__file__).parents[1] / "tools" / "extract_run_traces.py"
spec = importlib.util.spec_from_file_location("extract_run_traces_tool", TOOL)
assert spec is not None and spec.loader is not None
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def test_run_times_uses_batch_result_json(tmp_path: Path) -> None:
    run_dir = tmp_path / "p10"
    _ = run_dir.mkdir()
    (run_dir / "p10.json").write_text(
        '{"started_at": "2026-12-01T08:00:00+00:00", "ended_at": "2026-12-01T09:00:00+00:00"}',
        encoding="utf-8",
    )

    times = module.run_times(run_dir, tmp_path / "ground-truth")

    assert times == (
        datetime(2026, 12, 1, 8, 0, tzinfo=UTC),
        datetime(2026, 12, 1, 9, 0, tzinfo=UTC),
    )
