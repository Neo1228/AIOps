from __future__ import annotations

import json
from pathlib import Path

import pytest

from aiops_evaluation.adapters.cli import EXIT_INPUT_ERROR, main


def _run(dataset: tuple[Path, Path], flag: str, capsys: pytest.CaptureFixture[str], *extra: str):
    judgments, truth_dir = dataset
    code = main([flag, str(judgments), "--ground-truth-dir", str(truth_dir), *extra])
    captured = capsys.readouterr()
    return code, captured


def test_main_reports_when_judgments_flag_given(dataset, capsys) -> None:
    code, captured = _run(dataset, "--judgments", capsys)

    assert code == 0
    report = json.loads(captured.out)
    assert report["method"] == "a2"
    assert report["label_grace_seconds"] == 30.0
    assert "deprecated" not in captured.err


def test_main_accepts_deprecated_judgements_alias_with_notice(dataset, capsys) -> None:
    code, captured = _run(dataset, "--judgements", capsys)
    expected_code, expected = _run(dataset, "--judgments", capsys)

    assert code == expected_code == 0
    assert captured.out == expected.out
    assert "--judgements is deprecated" in captured.err


def test_main_reports_override_grace_when_grace_seconds_given(dataset, capsys) -> None:
    code, captured = _run(dataset, "--judgments", capsys, "--grace-seconds", "5")

    assert code == 0
    assert json.loads(captured.out)["label_grace_seconds"] == 5.0


def test_main_rejects_negative_grace(dataset, capsys) -> None:
    code, _ = _run(dataset, "--judgments", capsys, "--grace-seconds", "-1")

    assert code == EXIT_INPUT_ERROR
