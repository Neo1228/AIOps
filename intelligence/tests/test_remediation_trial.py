import importlib.util
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

ROOT = Path(__file__).resolve().parents[2]
TOOL = ROOT / "experiments" / "tools" / "remediation_trial.py"
spec = importlib.util.spec_from_file_location("remediation_trial", TOOL)
assert spec is not None and spec.loader is not None
trial = importlib.util.module_from_spec(spec)
with patch.object(sys, "path", [str(TOOL.parent), *sys.path]):
    spec.loader.exec_module(trial)


def dump_result(stdout: bytes = b"complete dump", returncode: int = 0) -> subprocess.CompletedProcess:
    return subprocess.CompletedProcess([], returncode, stdout=stdout, stderr=b"dump failed")


def test_dump_schema_publishes_complete_file_and_cleans_temporary_file(tmp_path, monkeypatch):
    destination = tmp_path / "schema.dump"
    monkeypatch.setattr(trial.subprocess, "run", lambda *args, **kwargs: dump_result())
    link = trial.os.link

    def check_before_publication(source, target):
        assert Path(source).parent == tmp_path
        assert Path(source).read_bytes() == b"complete dump"
        assert not destination.exists()
        link(source, target)

    monkeypatch.setattr(trial.os, "link", check_before_publication)
    trial.dump_schema("p8_trial", destination)
    assert destination.read_bytes() == b"complete dump"
    assert list(tmp_path.iterdir()) == [destination]


@pytest.mark.parametrize("entry", ["file", "symlink", "dangling_symlink"])
def test_dump_schema_refuses_existing_entry_without_running_dump(tmp_path, monkeypatch, entry):
    destination = tmp_path / "schema.dump"
    if entry == "file":
        destination.write_bytes(b"original")
    else:
        target = tmp_path / "target"
        if entry == "symlink":
            target.write_bytes(b"original")
        destination.symlink_to(target)
    run = MagicMock()
    monkeypatch.setattr(trial.subprocess, "run", run)
    with pytest.raises(FileExistsError):
        trial.dump_schema("p8_trial", destination)
    run.assert_not_called()
    if entry == "file":
        assert destination.read_bytes() == b"original"
    else:
        assert destination.is_symlink()
        assert destination.readlink() == target
        if entry == "symlink":
            assert target.read_bytes() == b"original"
        else:
            assert not target.exists()


def test_dump_schema_refuses_concurrent_publication_and_cleans_temporary_file(tmp_path, monkeypatch):
    destination = tmp_path / "schema.dump"
    barrier = threading.Barrier(2)

    def run(*args, **kwargs):
        barrier.wait(timeout=5)
        return dump_result(threading.current_thread().name.encode())

    monkeypatch.setattr(trial.subprocess, "run", run)

    def dump():
        try:
            trial.dump_schema("p8_trial", destination)
            return None
        except FileExistsError as error:
            return error

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(lambda _: dump(), range(2)))
    assert sum(result is None for result in results) == 1
    assert sum(isinstance(result, FileExistsError) for result in results) == 1
    assert destination.read_bytes().startswith(b"ThreadPoolExecutor")
    assert list(tmp_path.iterdir()) == [destination]


@pytest.mark.parametrize("stdout,returncode", [(b"", 0), (b"partial", 1)])
def test_dump_schema_rejects_failed_dump_without_publishing(tmp_path, monkeypatch, stdout, returncode):
    monkeypatch.setattr(trial.subprocess, "run", lambda *args, **kwargs: dump_result(stdout, returncode))
    with pytest.raises(RuntimeError, match="dump failed"):
        trial.dump_schema("p8_trial", tmp_path / "schema.dump")
    assert list(tmp_path.iterdir()) == []


def test_dump_schema_cleans_temporary_file_when_publication_fails(tmp_path, monkeypatch):
    monkeypatch.setattr(trial.subprocess, "run", lambda *args, **kwargs: dump_result())
    monkeypatch.setattr(trial.os, "link", MagicMock(side_effect=OSError("link failed")))
    with pytest.raises(OSError, match="link failed"):
        trial.dump_schema("p8_trial", tmp_path / "schema.dump")
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("trial_fails", [False, True])
def test_main_preserves_trial_exception_when_dump_collides(tmp_path, monkeypatch, capsys, trial_fails):
    output = tmp_path / "trial.json"
    logs = tmp_path / "trial-logs"
    logs.mkdir()
    destination = logs / "schema.dump"
    destination.write_bytes(b"original")
    connection = MagicMock()
    monkeypatch.setattr(trial, "connect", MagicMock(return_value=connection))
    monkeypatch.setattr(trial, "migrate", MagicMock())
    monkeypatch.setattr(trial, "database_url", lambda: "dbname=intelligence")
    monkeypatch.setattr(trial, "Service", MagicMock(return_value=MagicMock()))
    monkeypatch.setattr(trial, "Approver", MagicMock(return_value=MagicMock()))
    monkeypatch.setattr(trial, "parameter", lambda *args: "original")
    monkeypatch.setattr(trial, "reset_parameters", MagicMock())
    monkeypatch.setattr(trial, "time", SimpleNamespace(sleep=lambda _: None))
    load = MagicMock(side_effect=RuntimeError("trial failure") if trial_fails else None)
    monkeypatch.setattr(trial, "load", load)

    expected = RuntimeError if trial_fails else FileExistsError
    with pytest.raises(expected, match="trial failure" if trial_fails else "schema.dump"):
        trial.main(["--name", "trial", "--out", str(output)])
    if trial_fails:
        assert "schema.dump" in capsys.readouterr().err
    assert destination.read_bytes() == b"original"


@pytest.mark.parametrize("trial_fails", [False, True])
@pytest.mark.parametrize("dump_failure", ["empty", "nonzero", "execution"])
def test_main_reports_dump_failure_without_masking_trial_error(
    tmp_path, monkeypatch, capsys, trial_fails, dump_failure
):
    output = tmp_path / "trial.json"
    monkeypatch.setattr(trial, "connect", MagicMock(return_value=MagicMock()))
    monkeypatch.setattr(trial, "migrate", MagicMock())
    monkeypatch.setattr(trial, "database_url", lambda: "dbname=intelligence")
    monkeypatch.setattr(trial, "Service", MagicMock(return_value=MagicMock()))
    monkeypatch.setattr(trial, "Approver", MagicMock(return_value=MagicMock()))
    monkeypatch.setattr(trial, "parameter", lambda *args: "original")
    monkeypatch.setattr(trial, "reset_parameters", MagicMock())
    monkeypatch.setattr(trial, "time", SimpleNamespace(sleep=lambda _: None))
    trial_error = RuntimeError("trial failure")
    monkeypatch.setattr(trial, "load", MagicMock(side_effect=trial_error if trial_fails else None))
    if dump_failure == "execution":
        run = MagicMock(side_effect=OSError("dump execution failed"))
    else:
        result = dump_result(b"", 0) if dump_failure == "empty" else dump_result(b"partial", 1)
        run = MagicMock(return_value=result)
    monkeypatch.setattr(trial.subprocess, "run", run)

    expected = RuntimeError if trial_fails or dump_failure != "execution" else OSError
    with pytest.raises(expected) as raised:
        trial.main(["--name", "trial", "--out", str(output)])
    if trial_fails:
        assert raised.value is trial_error
        assert (
            "dump execution failed" if dump_failure == "execution" else "dump failed"
        ) in capsys.readouterr().err
    else:
        assert "dump" in str(raised.value)
    assert not (tmp_path / "trial-logs" / "schema.dump").exists()
    assert not output.exists()
