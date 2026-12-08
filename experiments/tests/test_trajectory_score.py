from __future__ import annotations

import importlib.util
import json
from pathlib import Path

TOOL = Path(__file__).parents[1] / "tools" / "trajectory_score.py"
spec = importlib.util.spec_from_file_location("trajectory_score", TOOL)
assert spec is not None and spec.loader is not None
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def test_score_aggregates_case_and_overall_metrics() -> None:
    documents = [
        {
            "results": [
                {
                    "case": "two-step-sum",
                    "check_ok": True,
                    "tools_ok": True,
                    "tool_calls": ["calculator", "calculator"],
                    "expected_tools": ["calculator"],
                    "latency_ms": 100.0,
                },
                {
                    "case": "two-step-sum",
                    "check_ok": False,
                    "tools_ok": False,
                    "tool_calls": ["calculator"],
                    "expected_tools": ["calculator"],
                    "latency_ms": 300.0,
                },
                {
                    "case": "time-then-year",
                    "check_ok": True,
                    "tools_ok": True,
                    "tool_calls": ["current_time"],
                    "expected_tools": ["current_time"],
                    "latency_ms": 200.0,
                },
            ]
        }
    ]

    score = module.score_documents(documents)

    first, second = score["cases"]
    assert first["case"] == "two-step-sum"
    assert first["requests"] == 2
    assert first["correctness"] == 0.5
    assert first["adherence"] == 0.5
    assert first["latency_p50_ms"] == 100.0
    assert first["latency_p95_ms"] == 300.0
    assert second["latency_p50_ms"] == 200.0
    # 전체 정확도 2/3, 준수 2/3, 가중 점수 0.65*2/3 + 0.35*2/3
    overall = score["overall"]
    assert overall["correctness"] == round(2 / 3, 4)
    assert overall["adherence"] == round(2 / 3, 4)
    assert overall["tool_calls"] == 4
    assert overall["score"] == 0.6667
    assert overall["latency_p50_ms"] == 200.0
    assert overall["latency_p95_ms"] == 300.0


def test_missing_fields_are_excluded_without_failure() -> None:
    documents = {
        "results": [
            {"case": "broken"},
            {
                "case": "broken",
                "check_ok": None,
                "tools_ok": None,
                "latency_ms": "slow",
                "tool_calls": "calculator",
                "expected_tools": None,
            },
        ]
    }

    score = module.score_documents([documents])
    row = score["cases"][0]

    assert row["requests"] == 2
    assert row["correctness"] is None
    assert row["correctness_samples"] == 0
    assert row["adherence"] is None
    assert row["latency_p50_ms"] is None
    assert row["tool_calls"] == 0
    # 정확도·준수 표본이 없으므로 전체 점수는 내지 않는다.
    assert score["overall"]["score"] is None


def test_percentile_nearest_rank() -> None:
    assert module.percentile([400.0, 100.0, 300.0, 200.0], 50) == 200.0
    assert module.percentile([400.0, 100.0, 300.0, 200.0], 95) == 400.0
    assert module.percentile([], 50) is None


def test_cli_writes_json_and_markdown(tmp_path: Path, capsys) -> None:
    source = tmp_path / "tool-quality-test.json"
    source.write_text(
        json.dumps(
            {
                "results": [
                    {
                        "case": "only",
                        "check_ok": True,
                        "tools_ok": True,
                        "tool_calls": ["calculator"],
                        "expected_tools": ["calculator"],
                        "latency_ms": 150.0,
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    out = tmp_path / "score.json"

    assert module.main([str(source), "--out", str(out)]) == 0

    printed = capsys.readouterr().out
    assert "| **overall** |" in printed
    assert "Overall score: 1.0000" in printed
    score = json.loads(out.read_text(encoding="utf-8"))
    assert score["overall"]["score"] == 1.0
    assert score["sources"] == [str(source)]


def test_excess_tool_calls_requires_expected_counts() -> None:
    assert module.excess_tool_calls(["calculator", "calculator"], {"calculator": 1}) == 1
    assert module.excess_tool_calls(["calculator"], {"calculator": 2}) == 0
    assert module.excess_tool_calls(["calculator"], None) is None
    assert module.excess_tool_calls(["calculator"], {}) == 0


def test_score_reports_excess_only_when_all_requests_have_counts() -> None:
    documents = [
        {
            "results": [
                {
                    "case": "with-counts",
                    "check_ok": True,
                    "tools_ok": True,
                    "tool_calls": ["calculator", "calculator"],
                    "expected_tools": ["calculator"],
                    "expected_calls": {"calculator": 1},
                },
                {
                    "case": "without-counts",
                    "check_ok": True,
                    "tools_ok": True,
                    "tool_calls": ["calculator"],
                    "expected_tools": ["calculator"],
                },
            ]
        }
    ]

    score = module.score_documents(documents)
    rows = {row["case"]: row for row in score["cases"]}

    assert rows["with-counts"]["excess_calls"] == 1
    assert rows["with-counts"]["expected_calls_samples"] == 1
    assert rows["without-counts"]["excess_calls"] == 0
    assert rows["without-counts"]["expected_calls_samples"] == 0
    assert score["overall"]["excess_calls"] is None
