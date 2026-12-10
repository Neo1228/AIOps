import importlib.util
import json
import tempfile
from pathlib import Path

TOOL = Path(__file__).parents[2] / "infra" / "postgres" / "backup" / "status_exporter.py"
spec = importlib.util.spec_from_file_location("backup_status_exporter_sets", TOOL)
assert spec is not None and spec.loader is not None
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def _write_manifest(root: Path, name: str, finished: str, databases: list[dict]) -> None:
    directory = root / name / "20260102T000000Z"
    directory.mkdir(parents=True)
    (directory / "manifest.json").write_text(json.dumps({"finished_at": finished, "databases": databases}))


def test_sets_metrics_label_each_set_and_flag_missing_set() -> None:
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        _write_manifest(root, "postgres", "2026-01-02T00:00:00Z", [{"database": "chat", "size_bytes": 20}])
        metrics = module._metrics_sets(root, ("postgres", "intelligence-db"), root / "no-mountinfo")
        assert 'aiops_postgres_backup_last_success_timestamp_seconds{set="postgres"} 1767312000.0' in metrics
        assert 'aiops_postgres_backup_size_bytes{set="postgres",database="chat"} 20' in metrics
        assert 'aiops_postgres_backup_files_total{set="postgres"} 1' in metrics
        # 백업이 없는 set은 0으로 노출되어 PostgresBackupMissing(== 0)이 발화한다
        assert 'aiops_postgres_backup_last_success_timestamp_seconds{set="intelligence-db"} 0' in metrics
        assert 'aiops_postgres_backup_age_seconds{set="intelligence-db"} -1' in metrics


def test_mount_fstype_picks_longest_mount_point() -> None:
    with tempfile.TemporaryDirectory() as directory:
        mountinfo = Path(directory) / "mountinfo"
        mountinfo.write_text(
            "1 0 0:1 / / rw - overlay overlay rw\n2 1 0:2 / /backups rw,relatime - virtiofs virtiofs rw\n"
        )
        assert module._mount_fstype(Path("/backups"), mountinfo) == "virtiofs"
        assert module._mount_fstype(Path("/backups/postgres"), mountinfo) == "virtiofs"
        assert module._mount_fstype(Path("/other"), mountinfo) == "overlay"
        metrics = module._metrics_sets(Path("/backups"), ("postgres",), mountinfo)
        assert 'aiops_postgres_backup_off_vm_disk{fstype="virtiofs"} 1' in metrics
