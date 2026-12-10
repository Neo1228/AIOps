import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

ROOT = Path(__file__).resolve().parents[2]
TOOLS = ROOT / "experiments" / "tools"


def load_tool(name: str):
    spec = importlib.util.spec_from_file_location(name, TOOLS / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    with patch.object(sys, "path", [str(TOOLS), *sys.path]):
        spec.loader.exec_module(module)
    return module


dump = load_tool("trial_dump")
detection = load_tool("detection_trial")
remediation = load_tool("remediation_trial")


def dump_result(stdout: bytes = b"complete dump", returncode: int = 0) -> subprocess.CompletedProcess:
    return subprocess.CompletedProcess([], returncode, stdout=stdout, stderr=b"dump failed")


def test_both_trials_share_one_dump_implementation():
    assert detection.dump_schema_at_trial_end.__module__ == dump.dump_schema_at_trial_end.__module__
    assert remediation.dump_schema.__module__ == dump.dump_schema.__module__


def test_dump_command_targets_schema_with_custom_format(tmp_path, monkeypatch):
    run = MagicMock(return_value=dump_result())
    monkeypatch.setattr(dump.subprocess, "run", run)
    dump.dump_schema("p7_trial", tmp_path / "schema.dump")
    command = run.call_args.args[0]
    assert command[:3] == ["docker", "exec", "aiops-intelligence-db-1"]
    assert command[command.index("-n") + 1] == "p7_trial"
    assert "-Fc" in command


@pytest.mark.parametrize("trial_error", [None, RuntimeError("trial failure")])
def test_trial_end_dump_failure_is_raised_only_without_trial_error(
    tmp_path, monkeypatch, capsys, trial_error
):
    destination = tmp_path / "schema.dump"
    destination.write_bytes(b"original")
    monkeypatch.setattr(dump.subprocess, "run", MagicMock())
    if trial_error is None:
        with pytest.raises(FileExistsError):
            dump.dump_schema_at_trial_end("p7_trial", destination, trial_error)
    else:
        dump.dump_schema_at_trial_end("p7_trial", destination, trial_error)
        assert "schema dump 실패 (p7_trial)" in capsys.readouterr().err
    assert destination.read_bytes() == b"original"


def patch_detection(monkeypatch, tmp_path, load_failure=None, dump_run=None):
    service = MagicMock()
    service.stop.return_value = {"exit_code": 0}
    monkeypatch.setattr(detection, "connect", MagicMock(return_value=MagicMock()))
    monkeypatch.setattr(detection, "migrate", MagicMock())
    monkeypatch.setattr(detection, "database_url", lambda: "dbname=intelligence")
    monkeypatch.setattr(detection, "Service", MagicMock(return_value=service))
    monkeypatch.setattr(detection, "evaluate", lambda *args: {"ok": True})
    monkeypatch.setattr(detection.time, "sleep", lambda _: None)

    def run(command, *args, **kwargs):
        if command[0] == "docker":
            return (dump_run or dump_result)()
        if "export" in command:
            Path(command[command.index("--out") + 1]).write_text("{}", encoding="utf-8")
        elif load_failure is not None:
            raise load_failure
        return subprocess.CompletedProcess(command, 0, stdout="", stderr="")

    monkeypatch.setattr(detection.subprocess, "run", run)
    return service


def test_detection_trial_stores_schema_dump_next_to_logs(tmp_path, monkeypatch):
    service = patch_detection(monkeypatch, tmp_path)
    output = tmp_path / "trial.json"
    assert detection.main(["--name", "t1", "--out", str(output)]) == 0
    assert (tmp_path / "trial-logs" / "schema.dump").read_bytes() == b"complete dump"
    assert json.loads(output.read_text(encoding="utf-8"))["schema"] == "p7_t1"
    assert service.stop.call_count == 2


def test_detection_trial_keeps_trial_error_when_dump_fails(tmp_path, monkeypatch, capsys):
    trial_error = RuntimeError("trial failure")
    patch_detection(monkeypatch, tmp_path, load_failure=trial_error, dump_run=lambda: dump_result(b"", 1))
    with pytest.raises(RuntimeError) as raised:
        detection.main(["--name", "t1", "--out", str(tmp_path / "trial.json")])
    assert raised.value is trial_error
    assert "schema dump 실패 (p7_t1)" in capsys.readouterr().err
    assert not (tmp_path / "trial-logs" / "schema.dump").exists()


def test_detection_trial_fails_when_dump_fails_without_trial_error(tmp_path, monkeypatch):
    patch_detection(monkeypatch, tmp_path, dump_run=lambda: dump_result(b"", 1))
    output = tmp_path / "trial.json"
    with pytest.raises(RuntimeError, match="스키마 dump 실패"):
        detection.main(["--name", "t1", "--out", str(output)])
    assert not output.exists()


def test_detection_trial_dumps_even_when_process_stop_fails(tmp_path, monkeypatch):
    service = patch_detection(monkeypatch, tmp_path)
    service.stop.side_effect = RuntimeError("stop failed")
    with pytest.raises(RuntimeError, match="stop failed"):
        detection.main(["--name", "t1", "--out", str(tmp_path / "trial.json")])
    assert (tmp_path / "trial-logs" / "schema.dump").read_bytes() == b"complete dump"
