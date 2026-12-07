from __future__ import annotations

import importlib.util
import json
from pathlib import Path

TOOL = Path(__file__).parents[1] / "tools" / "provider_fault_compare.py"
spec = importlib.util.spec_from_file_location("provider_fault_compare", TOOL)
assert spec is not None and spec.loader is not None
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def test_load_run_aggregates_status_and_latency(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    run_dir = tmp_path / "experiments" / "runs" / "r-test"
    run_dir.mkdir(parents=True)
    (run_dir / "load.jsonl").write_text(
        "\n".join(
            json.dumps({"status": status, "latency_ms": latency})
            for status, latency in [(201, 100.0), (201, 200.0), (504, 300.0), (504, 400.0)]
        ),
        encoding="utf-8",
    )
    result = {
        "faults_input": [{"run_id": "r-test"}],
        "metrics": {
            "faults": [
                {
                    "mttd_seconds": 10.0,
                    "mttr_seconds": 20.0,
                    "human_pages": 0,
                    "fault_incidents": 1,
                    "validity_flags": [],
                    "remediations": [{"runbook": "raise", "state": "VERIFIED"}],
                }
            ]
        },
    }
    path = tmp_path / "result.json"
    path.write_text(json.dumps(result), encoding="utf-8")
    summary = module.load_run(path)
    assert (summary["requests"], summary["success"], summary["failure"]) == (4, 2, 2)
    assert summary["p50"] == 300.0
    assert summary["p95"] == 400.0
    assert summary["remediations"] == "raise:VERIFIED"
