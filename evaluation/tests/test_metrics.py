from __future__ import annotations

import json
from pathlib import Path

import pytest
from conftest import BASE, judgment

from aiops_evaluation.adapters.cli import main
from aiops_evaluation.adapters.judgments_jsonl import parse_judgment, read_judgments
from aiops_evaluation.domain.judgment import JudgmentError
from aiops_evaluation.domain.metrics import nearest_rank


@pytest.mark.parametrize(
    ("values", "quantile", "expected"),
    [([], 0.95, None), ([7.0], 0.95, 7.0), (list(range(1, 21)), 0.95, 19), (list(range(1, 101)), 0.95, 95)],
)
def test_nearest_rank_returns_ceil_rank_value_when_values_given(values, quantile, expected) -> None:
    assert nearest_rank(values, quantile) == expected


def test_parse_judgment_rejects_record_when_repeat_lacks_target() -> None:
    record = judgment("x", "r-1", BASE, "REPEAT", "i1")

    with pytest.raises(JudgmentError, match="repeat_of"):
        parse_judgment(record)


@pytest.mark.parametrize(
    ("name", "value"),
    [("llm_tokens", 1.5), ("llm_tokens", -1), ("processing_ms", "fast"), ("observed_at", "2026")],
)
def test_parse_judgment_rejects_record_when_field_malformed(name: str, value: object) -> None:
    record = judgment("x", "r-1", BASE, "NEW", "i1")
    record[name] = value

    with pytest.raises((JudgmentError, ValueError)):
        parse_judgment(record)


def test_read_judgments_reports_line_number_when_field_missing(tmp_path: Path) -> None:
    record = judgment("x", "r-1", BASE, "NEW", "i1")
    del record["fingerprint"]
    path = tmp_path / "j.jsonl"
    path.write_text(json.dumps(judgment("ok", "r-1", BASE, "NEW", "i1")) + "\n\n" + json.dumps(record) + "\n")

    with pytest.raises(JudgmentError, match=r"j\.jsonl:3: missing fields \['fingerprint'\]"):
        list(read_judgments(path))


def test_cli_writes_report_json_when_split_selected(dataset, tmp_path: Path, capsys) -> None:
    judgments, truth_dir = dataset
    out = tmp_path / "report.json"

    code = main(
        [
            "--judgments",
            str(judgments),
            "--ground-truth-dir",
            str(truth_dir),
            "--split",
            "eval",
            "--out",
            str(out),
        ]
    )

    report = json.loads(out.read_text())
    assert code == 0
    assert json.loads(capsys.readouterr().out) == report
    assert report["split"] == "eval"
    assert report["repeat"]["precision"] == 1.0
    assert report["scored_runs"][0]["split"] == "eval"


def test_cli_returns_input_error_when_judgments_missing(tmp_path: Path, capsys) -> None:
    code = main(["--judgments", str(tmp_path / "none.jsonl"), "--ground-truth-dir", str(tmp_path)])

    assert code == 2
    assert "input error" in capsys.readouterr().err
