"""평가기 실행: `python -m aiops_evaluation --judgements <jsonl> --ground-truth-dir evaluation/ground-truth`.

출력: 평가 보고 JSON (표준 출력, `--out` 지정 시 파일). 종료 코드: 0 완료, 2 입력 오류.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import sys
from pathlib import Path
from typing import Any

from aiops_evaluation.adapters.ground_truth_json import (
    INVALIDATED_RUNS_FILE,
    read_ground_truth_dir,
    read_invalidated_runs,
)
from aiops_evaluation.adapters.judgements_jsonl import read_judgements
from aiops_evaluation.application.evaluate import EvaluationReport, evaluate
from aiops_evaluation.domain.ground_truth import DEFAULT_LABEL_GRACE_SECONDS, GroundTruthError
from aiops_evaluation.domain.judgement import JudgementError
from aiops_evaluation.domain.split import SplitSelection

EXIT_INPUT_ERROR = 2


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="aiops_evaluation", description="분석 결과와 정답 비교 지표")
    parser.add_argument("--judgements", type=Path, required=True, help="분석 시스템 내보내기 JSONL")
    parser.add_argument("--ground-truth-dir", type=Path, default=Path("evaluation/ground-truth"))
    parser.add_argument(
        "--split", choices=[s.value for s in SplitSelection], default=SplitSelection.ALL.value
    )
    parser.add_argument(
        "--grace-seconds",
        type=float,
        default=DEFAULT_LABEL_GRACE_SECONDS,
        help="정답 구간 유예: remove 단계 시작 이후 원인 라벨 유지 시간(초)",
    )
    parser.add_argument("--out", type=Path, help="보고 JSON 저장 경로")
    parser.add_argument(
        "--invalidated-runs",
        type=Path,
        help=f"사후 무효 실행 목록 TOML (기본: 정답 디렉터리 상위의 {INVALIDATED_RUNS_FILE})",
    )
    return parser.parse_args(argv)


def report_to_dict(report: EvaluationReport) -> dict[str, Any]:
    return json.loads(json.dumps(dataclasses.asdict(report), default=str))


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.grace_seconds < 0:
        print("--grace-seconds must be >= 0", file=sys.stderr)
        return EXIT_INPUT_ERROR
    try:
        invalidated_path = args.invalidated_runs or args.ground_truth_dir.parent / INVALIDATED_RUNS_FILE
        truths, unusable = read_ground_truth_dir(
            args.ground_truth_dir, read_invalidated_runs(invalidated_path)
        )
        report = evaluate(
            read_judgements(args.judgements),
            truths,
            SplitSelection(args.split),
            args.grace_seconds,
            unusable,
        )
    except (OSError, JudgementError, GroundTruthError) as exc:
        print(f"input error: {exc}", file=sys.stderr)
        return EXIT_INPUT_ERROR
    text = json.dumps(report_to_dict(report), ensure_ascii=False, indent=2)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0
