import importlib.util
import json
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
    monkeypatch.setattr(trial, "TrialService", MagicMock(return_value=MagicMock()))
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
    monkeypatch.setattr(trial, "TrialService", MagicMock(return_value=MagicMock()))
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


@pytest.mark.parametrize("trial_fails", [False, True])
@pytest.mark.parametrize("cleanup_failure", [None, "approver", "watch", "work", "reset"])
def test_main_always_dumps_and_preserves_first_error_when_cleanup_fails(
    tmp_path, monkeypatch, capsys, trial_fails, cleanup_failure
):
    output = tmp_path / "trial.json"
    events = []
    trial_error = RuntimeError("trial failure")
    cleanup_error = RuntimeError("cleanup failure")
    monkeypatch.setattr(trial, "connect", MagicMock(return_value=MagicMock()))
    monkeypatch.setattr(trial, "migrate", MagicMock())
    monkeypatch.setattr(trial, "database_url", lambda: "dbname=intelligence")
    monkeypatch.setattr(trial, "parameter", lambda *args: "original")
    monkeypatch.setattr(trial, "time", SimpleNamespace(sleep=lambda _: None))

    def cleanup(name):
        events.append(name)
        if cleanup_failure == name:
            raise cleanup_error
        return {"exit_code": 0}

    def service(name, *args):
        return SimpleNamespace(stop=lambda: cleanup(name))

    approver = SimpleNamespace(start=lambda: None, stop=lambda: cleanup("approver"), approved=[])
    monkeypatch.setattr(trial, "TrialService", service)
    monkeypatch.setattr(trial, "Approver", lambda *args: approver)
    monkeypatch.setattr(trial, "reset_parameters", lambda *args: cleanup("reset"))
    monkeypatch.setattr(trial, "load", MagicMock(side_effect=trial_error if trial_fails else None))

    def run(command, **kwargs):
        events.append("dump")
        assert command[-3:] == ["-n", "p8_trial", "-Fc"]
        return dump_result()

    monkeypatch.setattr(trial.subprocess, "run", run)
    result = MagicMock(return_value=0)
    monkeypatch.setattr(trial, "write_result", result)
    if trial_fails or cleanup_failure:
        with pytest.raises(RuntimeError) as raised:
            trial.main(["--name", "trial", "--out", str(output)])
        assert raised.value is (trial_error if trial_fails else cleanup_error)
        result.assert_not_called()
        if trial_fails and cleanup_failure:
            assert "cleanup failure" in capsys.readouterr().err
    else:
        assert trial.main(["--name", "trial", "--out", str(output)]) == 0
        result.assert_called_once()
        assert (tmp_path / "trial-logs" / "run-info.json").exists()
    assert events == ["approver", "watch", "work", "reset", "dump"]
    assert (tmp_path / "trial-logs" / "schema.dump").read_bytes() == b"complete dump"


def test_main_writes_dump_and_normal_outputs_when_trial_succeeds(tmp_path, monkeypatch, capsys):
    output = tmp_path / "trial.json"
    monkeypatch.setattr(trial, "connect", MagicMock(return_value=MagicMock()))
    monkeypatch.setattr(trial, "migrate", MagicMock())
    monkeypatch.setattr(trial, "database_url", lambda: "dbname=intelligence")
    monkeypatch.setattr(
        trial, "TrialService", MagicMock(return_value=MagicMock(stop=lambda: {"exit_code": 0}))
    )
    monkeypatch.setattr(
        trial, "Approver", lambda *args: SimpleNamespace(start=lambda: None, stop=lambda: None, approved=[])
    )
    monkeypatch.setattr(trial, "parameter", lambda *args: "original")
    monkeypatch.setattr(trial, "reset_parameters", MagicMock())
    monkeypatch.setattr(trial, "load", MagicMock())
    monkeypatch.setattr(trial, "time", SimpleNamespace(sleep=lambda _: None))
    monkeypatch.setattr(trial, "evaluate", lambda *args: {"example": 1})

    def run(command, **kwargs):
        if command[0] == "docker":
            return dump_result()
        Path(command[command.index("--out") + 1]).write_text("{}", encoding="utf-8")
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(trial.subprocess, "run", run)
    assert trial.main(["--name", "trial", "--out", str(output)]) == 0
    logs = tmp_path / "trial-logs"
    result = json.loads(output.read_text())
    assert result["schema"] == "p8_trial"
    assert result["metrics"] == {"example": 1}
    assert result["exports"] == [str(logs / "export.json"), str(logs / "remediation.json")]
    assert json.loads((logs / "run-info.json").read_text())["processes"] == {
        "watch": {"exit_code": 0},
        "work": {"exit_code": 0},
    }
    assert (logs / "schema.dump").read_bytes() == b"complete dump"
    assert json.loads(capsys.readouterr().out) == {"example": 1}


@pytest.mark.parametrize(
    "stage,expected",
    [
        ("schema", []),
        ("migrate", ["dump"]),
        ("conninfo", ["dump"]),
        ("watch", ["reset", "dump"]),
        ("work", ["watch", "reset", "dump"]),
        ("parameter_first", ["dump"]),
        ("parameter_second", ["dump"]),
        ("approver_construct", ["watch", "work", "reset", "dump"]),
        ("approver_start", ["watch", "work", "reset", "dump"]),
        ("approver_started", ["approver", "watch", "work", "reset", "dump"]),
    ],
)
def test_main_cleans_completed_initialization_on_failure(tmp_path, monkeypatch, capsys, stage, expected):
    events = []
    failure = RuntimeError(f"{stage} failure")
    cleanup_failure = RuntimeError("cleanup failure")
    admin = MagicMock()
    if stage == "schema":
        admin.__enter__.return_value.execute.side_effect = failure
    monkeypatch.setattr(trial, "connect", MagicMock(return_value=admin))
    monkeypatch.setattr(trial, "migrate", MagicMock(side_effect=failure if stage == "migrate" else None))
    monkeypatch.setattr(
        trial,
        "database_url",
        MagicMock(side_effect=failure if stage == "conninfo" else None, return_value="dbname=intelligence"),
    )

    def cleanup(name):
        events.append(name)
        if name == "watch" and stage == "work":
            raise cleanup_failure

    def service(name, *args):
        if stage == name:
            raise failure
        return SimpleNamespace(stop=lambda: cleanup(name))

    monkeypatch.setattr(trial, "TrialService", service)
    monkeypatch.setattr(trial, "reset_parameter_names", lambda *args: ["first", "second"])

    def parameter(endpoint, name):
        if stage == f"parameter_{name}":
            raise failure
        return "original"

    monkeypatch.setattr(trial, "parameter", parameter)
    approver = SimpleNamespace(start=MagicMock(), stop=lambda: cleanup("approver"))
    if stage in {"approver_start", "approver_started"}:
        approver.start.side_effect = failure
    if stage == "approver_started":
        approver.ident = 123
    monkeypatch.setattr(
        trial,
        "Approver",
        MagicMock(side_effect=failure if stage == "approver_construct" else None, return_value=approver),
    )
    monkeypatch.setattr(trial, "reset_parameters", lambda *args: cleanup("reset"))
    monkeypatch.setattr(trial, "dump_schema", lambda *args: cleanup("dump"))
    monkeypatch.setattr(trial, "load", MagicMock())

    with pytest.raises(RuntimeError) as raised:
        trial.main(["--name", "trial", "--out", str(tmp_path / "trial.json")])
    assert raised.value is failure
    assert events == expected
    trial.load.assert_not_called()
    if stage.startswith("parameter_"):
        assert not any(event in events for event in ("watch", "work", "reset", "approver"))
        trial.Approver.assert_not_called()
    if stage == "work":
        assert "cleanup failure" in capsys.readouterr().err


@pytest.mark.parametrize("first_failure", ["read", "restore"])
def test_reset_parameters_attempts_remaining_parameters_when_first_fails(monkeypatch, first_failure):
    reads = []
    writes = []
    sleeps = []

    def read_parameter(endpoint, name):
        reads.append(name)
        if name == "first" and first_failure == "read":
            raise OSError("read failed")
        return "changed"

    def write_parameter(endpoint, action, body):
        writes.append(body["Name"])
        if body["Name"] == "first":
            raise OSError("restore failed")

    monkeypatch.setattr(trial, "parameter", read_parameter)
    monkeypatch.setattr(trial, "ssm", write_parameter)
    monkeypatch.setattr(trial.time, "sleep", sleeps.append)
    resets = []
    args = SimpleNamespace(ssm_endpoint_url="local", reset_wait_seconds=3)
    with pytest.raises(RuntimeError, match=f"first: {first_failure} failed"):
        trial.reset_parameters(args, {"first": "one", "second": "two"}, resets)
    assert reads == ["first", "second"]
    assert writes == (["second"] if first_failure == "read" else ["first", "second"])
    assert [entry["parameter"] for entry in resets] == ["second"]
    assert sleeps == [3]


def test_main_preserves_trial_error_and_reports_all_reset_failures(tmp_path, monkeypatch, capsys):
    failure = RuntimeError("trial failure")
    monkeypatch.setattr(trial, "connect", MagicMock(return_value=MagicMock()))
    monkeypatch.setattr(trial, "migrate", MagicMock())
    monkeypatch.setattr(trial, "database_url", lambda: "dbname=intelligence")
    monkeypatch.setattr(trial, "reset_parameter_names", lambda *args: ["first", "second"])
    reads = []

    def parameter(endpoint, name):
        reads.append(name)
        if len(reads) > 2:
            raise OSError(f"{name} unavailable")
        return "original"

    monkeypatch.setattr(trial, "parameter", parameter)
    monkeypatch.setattr(trial, "TrialService", MagicMock(return_value=MagicMock()))
    monkeypatch.setattr(trial, "Approver", MagicMock(return_value=MagicMock()))
    monkeypatch.setattr(trial, "load", MagicMock(side_effect=failure))
    dump = MagicMock()
    monkeypatch.setattr(trial, "dump_schema", dump)
    with pytest.raises(RuntimeError) as raised:
        trial.main(["--name", "trial", "--out", str(tmp_path / "trial.json")])
    assert raised.value is failure
    assert reads == ["first", "second", "first", "second"]
    error = capsys.readouterr().err
    assert "first: first unavailable" in error
    assert "second: second unavailable" in error
    dump.assert_called_once()


@pytest.mark.parametrize("process_created", [False, True])
@pytest.mark.parametrize("stop_fails", [False, True])
def test_trial_service_cleans_partial_startup(monkeypatch, capsys, process_created, stop_fails):
    failure = RuntimeError("startup failure")
    handle = MagicMock()
    handle.closed = False

    def initialize(service, *args, **kwargs):
        service._handle = handle
        if process_created:
            service.process = object()
        raise failure

    stop = MagicMock(side_effect=RuntimeError("stop failure") if stop_fails else None)
    monkeypatch.setattr(trial.Service, "__init__", initialize)
    monkeypatch.setattr(trial.TrialService, "stop", stop)
    with pytest.raises(RuntimeError) as raised:
        trial.TrialService()
    assert raised.value is failure
    assert stop.call_count == int(process_created)
    handle.close.assert_called_once()
    if process_created and stop_fails:
        assert "stop failure" in capsys.readouterr().err


@pytest.mark.parametrize("failure_stage", [None, "scenario", "runner", "wait", "gap"])
def test_main_exercises_two_scenario_lifecycle_without_external_services(
    tmp_path, monkeypatch, failure_stage
):
    events = []
    output = tmp_path / "trial.json"
    sources = [tmp_path / "first.toml", tmp_path / "second.toml"]
    for source in sources:
        source.write_text("[phases]\nbaseline = 1\ninject = 1\n", encoding="utf-8")
    failure = RuntimeError(f"{failure_stage} failure")
    monkeypatch.setattr(trial, "connect", MagicMock(return_value=MagicMock()))
    monkeypatch.setattr(trial, "migrate", MagicMock())
    monkeypatch.setattr(trial, "database_url", lambda: "dbname=intelligence")
    monkeypatch.setattr(trial, "reset_parameter_names", lambda *args: ["local-parameter"])
    state = {"value": "original"}
    monkeypatch.setattr(trial, "parameter", lambda *args: state["value"])

    def ssm(endpoint, action, body):
        assert action == "PutParameter"
        events.append("restore")
        state["value"] = body["Value"]

    monkeypatch.setattr(trial, "ssm", ssm)
    monkeypatch.setattr(trial, "time", SimpleNamespace(sleep=lambda seconds: events.append("sleep")))
    monkeypatch.setattr(
        trial, "TrialService", lambda name, *args: SimpleNamespace(stop=lambda: events.append(f"stop-{name}"))
    )
    monkeypatch.setattr(
        trial,
        "Approver",
        lambda *args: SimpleNamespace(
            start=lambda: events.append("start-approver"),
            stop=lambda: events.append("stop-approver"),
            approved=[],
        ),
    )
    make_scenario = trial.trial_scenario

    def scenario(source, args, target):
        events.append(f"scenario-{source.stem}")
        if failure_stage == "scenario":
            raise failure
        return make_scenario(source, args, target)

    monkeypatch.setattr(trial, "trial_scenario", scenario)

    def wait(conninfo, args, log):
        events.append("wait")
        if failure_stage == "wait":
            raise failure
        return 1.5

    monkeypatch.setattr(trial, "wait_terminal", wait)
    monkeypatch.setattr(trial, "fault_of_log", lambda log: {"log": log.name})
    monkeypatch.setattr(trial, "evaluate", lambda *args: {"synthetic": True})

    def run(command, **kwargs):
        if command[0] == "docker":
            events.append("dump")
            assert command[-3:] == ["-n", "p8_trial", "-Fc"]
            return dump_result()
        if "aiops_experiments.loadgen" in command:
            seed = command[command.index("--seed") + 1]
            events.append(f"load-{seed}")
            if seed == "13" and failure_stage == "gap":
                raise failure
            return subprocess.CompletedProcess(command, 0, stdout="load\n", stderr="")
        if "aiops_experiments.runner" in command:
            events.append("runner")
            state["value"] = "changed"
            if failure_stage == "runner":
                raise failure
            return subprocess.CompletedProcess(command, 0, stdout="synthetic\n", stderr="")
        assert "--out" in command
        events.append("export")
        Path(command[command.index("--out") + 1]).write_text("{}", encoding="utf-8")
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(trial.subprocess, "run", run)
    argv = ["--name", "trial", "--out", str(output)]
    for source in sources:
        argv += ["--scenario", str(source)]

    if failure_stage:
        with pytest.raises(RuntimeError) as raised:
            trial.main(argv)
        assert raised.value is failure
        assert not output.exists()
        assert "export" not in events
    else:
        assert trial.main(argv) == 0
        result = json.loads(output.read_text(encoding="utf-8"))
        assert result["faults_input"] == [{"log": "fault-1.log"}, {"log": "fault-2.log"}]
        assert result["terminal_wait_seconds"] == [1.5, 1.5]
        assert [entry["to"] for entry in result["parameter_resets"]] == ["original", "original"]
        assert events == [
            "start-approver",
            "load-7",
            "scenario-first",
            "runner",
            "wait",
            "restore",
            "sleep",
            "load-13",
            "scenario-second",
            "runner",
            "wait",
            "sleep",
            "stop-approver",
            "stop-watch",
            "stop-work",
            "restore",
            "sleep",
            "dump",
            "export",
            "export",
        ]
        assert "baseline = 20" in (tmp_path / "trial-logs" / "scenario-1.toml").read_text()
    assert state["value"] == "original"
    assert events.index("stop-approver") < events.index("stop-watch") < events.index("stop-work")
    assert events.index("stop-work") < events.index("dump")
    assert (tmp_path / "trial-logs" / "schema.dump").read_bytes() == b"complete dump"
