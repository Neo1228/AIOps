import importlib.util
import json
import tempfile
from pathlib import Path

TOOL = Path(__file__).parents[2] / "infra" / "postgres" / "backup" / "status_exporter.py"
spec = importlib.util.spec_from_file_location("backup_status_exporter", TOOL)
assert spec is not None and spec.loader is not None
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def test_latest_manifest_metrics() -> None:
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        older = root / "20260101T000000Z"
        older.mkdir()
        (older / "manifest.json").write_text(
            json.dumps(
                {
                    "finished_at": "2026-01-01T00:00:00Z",
                    "databases": [{"database": "chat", "size_bytes": 10}],
                }
            )
        )
        latest = root / "20260102T000000Z"
        latest.mkdir()
        (latest / "manifest.json").write_text(
            json.dumps(
                {
                    "finished_at": "2026-01-02T00:00:00Z",
                    "databases": [
                        {"database": "chat", "size_bytes": 20},
                        {"database": "usage", "size_bytes": 30},
                    ],
                }
            )
        )
        metrics = module._metrics(root)

    assert 'aiops_postgres_backup_size_bytes{database="chat"} 20' in metrics
    assert 'aiops_postgres_backup_size_bytes{database="usage"} 30' in metrics
    assert "aiops_postgres_backup_files_total 2" in metrics
    assert "aiops_postgres_backup_last_success_timestamp_seconds 1767312000.0" in metrics


def test_missing_manifest_reports_zero_and_negative_age() -> None:
    with tempfile.TemporaryDirectory() as directory:
        metrics = module._metrics(Path(directory))
    assert "aiops_postgres_backup_last_success_timestamp_seconds 0" in metrics
    assert "aiops_postgres_backup_age_seconds -1" in metrics
