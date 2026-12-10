import os
import subprocess
import tempfile
from pathlib import Path

SCRIPT = Path(__file__).parents[2] / "infra" / "postgres" / "backup" / "usage-report.sh"


def _run(root: Path, keep: str = "2") -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "BACKUP_KEEP_NEWEST": keep}
    return subprocess.run([str(SCRIPT), str(root)], capture_output=True, text=True, env=env, check=False)


def _make(root: Path, set_name: str, stamp: str, size: int) -> Path:
    directory = root / set_name / stamp
    directory.mkdir(parents=True)
    (directory / "chat.dump.age").write_bytes(b"x" * size)
    (directory / "manifest.json").write_text("{}")
    return directory


def test_reports_per_set_and_lists_candidates_without_deleting() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        dirs = [_make(root, "postgres", f"2026010{i}T000000Z", 100) for i in range(1, 5)]
        _make(root, "intelligence-db", "20260101T000000Z", 50)
        (root / "postgres" / ".tmp-x").mkdir()
        result = _run(root)
        assert result.returncode == 0, result.stderr
        out = result.stdout
        assert "postgres" in out and "20260101T000000Z" in out and "20260104T000000Z" in out
        assert "MANUAL APPROVAL REQUIRED" in out
        assert str(dirs[0]) in out and str(dirs[1]) in out
        assert str(dirs[2]) not in out and str(dirs[3]) not in out
        assert "candidates: 2 bytes=204" in out
        assert ".tmp-x" in out
        assert all(d.exists() for d in dirs)


def test_no_candidates_when_within_keep() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _make(root, "postgres", "20260101T000000Z", 10)
        result = _run(root, "5")
        assert result.returncode == 0
        assert "none" in result.stdout


def test_rejects_bad_keep_and_missing_root() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        assert _run(Path(tmp), "abc").returncode == 2
        assert _run(Path(tmp) / "nope").returncode == 1
