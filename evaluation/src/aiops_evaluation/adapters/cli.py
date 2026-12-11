"""평가기 실행: `python -m aiops_evaluation --judgments <jsonl> --ground-truth-dir evaluation/ground-truth`.

변경 추적 평가: `--judgments` 대신 `--change-rankings <jsonl>` (Top-1·Top-3 Accuracy, `--score-runs` 미사용).
Investigation 평가: `--investigations <jsonl>` (원인 서비스 정확도, 잘못된 확정·공개·판단 보류 비율, 복구, 토큰).
외부 데이터셋 근본 원인 순위 평가: `--rca-rankings <jsonl> --rca-labels <tsv> [--rca-reference <방식@모드>]` (EXP-0114: Top-k·MRR·Coverage·Avg@5,
방식·분리·시스템·결함별, Wilson 95% 구간, 사례 쌍 부트스트랩 차이).
지식 검토 대역: `--knowledge-candidates <jsonl> --decisions-out <jsonl>` (학습 분리 출처만 대조, 승인·기각 결정 파일).

출력: 평가 보고 JSON (표준 출력, `--out` 지정 시 파일). 종료 코드: 0 완료, 2 입력 오류.
`--judgements`: `--judgments`의 이전 철자 별칭 (사용 중단 예정, 표준 오류에 안내).
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import sys
from pathlib import Path
from typing import Any

from aiops_evaluation.adapters.change_rankings_jsonl import read_change_rankings
from aiops_evaluation.adapters.ground_truth_json import (
    INVALIDATED_RUNS_FILE,
    read_ground_truth_dir,
    read_invalidated_runs,
)
from aiops_evaluation.adapters.investigations_jsonl import read_investigations
from aiops_evaluation.adapters.judgments_jsonl import read_judgments
from aiops_evaluation.adapters.knowledge_jsonl import read_candidates, write_decisions
from aiops_evaluation.adapters.rca_files import read_rca_labels, read_rca_predictions
from aiops_evaluation.application.evaluate import EvaluationReport, evaluate
from aiops_evaluation.application.evaluate_changes import ChangeRankingReport, evaluate_change_rankings
from aiops_evaluation.application.evaluate_investigations import InvestigationReport, evaluate_investigations
from aiops_evaluation.application.evaluate_rca import evaluate_rca
from aiops_evaluation.application.review_knowledge import KnowledgeReviewReport, review_knowledge
from aiops_evaluation.domain.change_ranking import ChangeRankingError
from aiops_evaluation.domain.ground_truth import GroundTruthError
from aiops_evaluation.domain.investigation import InvestigationError
from aiops_evaluation.domain.judgment import JudgmentError
from aiops_evaluation.domain.knowledge import KnowledgeError
from aiops_evaluation.domain.rca_ranking import RcaRankingError
from aiops_evaluation.domain.split import SplitSelection

EXIT_INPUT_ERROR = 2
DEPRECATED_JUDGMENTS_FLAG = "--judgements"


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="aiops_evaluation", description="분석 결과와 정답 비교 지표")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument(
        "--rca-rankings",
        type=Path,
        help="외부 데이터셋 근본 원인 서비스 순위 JSONL (EXP-0114): --rca-labels 필수. Top-k·MRR·Coverage·Avg@5",
    )
    source.add_argument(
        "--judgments",
        DEPRECATED_JUDGMENTS_FLAG,
        dest="judgments",
        type=Path,
        help=f"분석 시스템 내보내기 JSONL ({DEPRECATED_JUDGMENTS_FLAG}: 이전 철자 별칭, 사용 중단 예정)",
    )
    source.add_argument(
        "--change-rankings",
        type=Path,
        help="변경 후보 순위 JSONL (contracts/events/change-ranking-export.v1.schema.json): Top-1·Top-3 Accuracy",
    )
    source.add_argument(
        "--investigations",
        type=Path,
        help="Investigation 결과 JSONL (contracts/events/investigation-export.v1.schema.json): "
        "원인 서비스 정확도, 잘못된 확정·공개·판단 보류 비율, 복구, 토큰, 도구 호출 (mode/fault_profile[/knowledge]별)",
    )
    source.add_argument(
        "--knowledge-candidates",
        type=Path,
        help="지식 후보 JSONL (contracts/events/knowledge-export.v1.schema.json): 학습 분리(train) 출처만 정답 대조 → "
        "승인·기각 결정 (검토 대역, --split 무시). --decisions-out 필수",
    )
    parser.add_argument(
        "--decisions-out",
        type=Path,
        help="검토 결정 JSONL 경로 (contracts/events/knowledge-review.v1.schema.json)",
    )
    parser.add_argument(
        "--rca-labels", type=Path, help="근본 원인 정답 TSV (evaluation/external/rcaeval/labels.tsv)"
    )
    parser.add_argument("--rca-reference", help="쌍 비교 기준 방식 (예: random@windowed)")
    parser.add_argument("--ground-truth-dir", type=Path, default=Path("evaluation/ground-truth"))
    parser.add_argument(
        "--split", choices=[s.value for s in SplitSelection], default=SplitSelection.ALL.value
    )
    parser.add_argument(
        "--grace-seconds",
        type=float,
        default=None,
        help="정답 구간 유예: remove 단계 시작 이후 원인 라벨 유지 시간(초). "
        "생략 시 실행별 정답 파일의 부하 생성기 응답 대기 상한(load.client_timeout_seconds), 기록 없으면 30",
    )
    parser.add_argument("--out", type=Path, help="보고 JSON 저장 경로")
    parser.add_argument(
        "--invalidated-runs",
        type=Path,
        help=f"사후 무효 실행 목록 TOML (기본: 정답 디렉터리 상위의 {INVALIDATED_RUNS_FILE})",
    )
    parser.add_argument(
        "--score-runs",
        type=Path,
        help="채점 대상 run_id 목록 파일(줄마다 1개). 반복 연결 대상은 전체 판정 기준 유지",
    )
    return parser.parse_args(argv)


def _read_run_scope(path: Path | None) -> set[str] | None:
    if path is None:
        return None
    return {line.strip() for line in path.read_text(encoding="utf-8").splitlines() if line.strip()}


def report_to_dict(
    report: EvaluationReport | ChangeRankingReport | InvestigationReport | KnowledgeReviewReport,
) -> dict[str, Any]:
    return json.loads(json.dumps(dataclasses.asdict(report), default=str))


def _run_rca(args: argparse.Namespace) -> int:
    if args.rca_labels is None:
        print("--rca-rankings requires --rca-labels", file=sys.stderr)
        return EXIT_INPUT_ERROR
    try:
        report = evaluate_rca(
            read_rca_predictions(args.rca_rankings),
            read_rca_labels(args.rca_labels),
            SplitSelection(args.split),
            args.rca_reference,
        )
    except (OSError, RcaRankingError) as exc:
        print(f"input error: {exc}", file=sys.stderr)
        return EXIT_INPUT_ERROR
    text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    raw_args = sys.argv[1:] if argv is None else argv
    if any(
        arg == DEPRECATED_JUDGMENTS_FLAG or arg.startswith(f"{DEPRECATED_JUDGMENTS_FLAG}=")
        for arg in raw_args
    ):
        print(f"{DEPRECATED_JUDGMENTS_FLAG} is deprecated; use --judgments", file=sys.stderr)
    if args.grace_seconds is not None and args.grace_seconds < 0:
        print("--grace-seconds must be >= 0", file=sys.stderr)
        return EXIT_INPUT_ERROR
    if (args.knowledge_candidates is None) != (args.decisions_out is None):
        print("--knowledge-candidates and --decisions-out must be given together", file=sys.stderr)
        return EXIT_INPUT_ERROR
    if args.rca_rankings is not None:
        return _run_rca(args)
    try:
        invalidated_path = args.invalidated_runs or args.ground_truth_dir.parent / INVALIDATED_RUNS_FILE
        truths, unusable = read_ground_truth_dir(
            args.ground_truth_dir, read_invalidated_runs(invalidated_path)
        )
        report: EvaluationReport | ChangeRankingReport | InvestigationReport | KnowledgeReviewReport
        if args.knowledge_candidates is not None:
            report = review_knowledge(
                read_candidates(args.knowledge_candidates), truths, args.grace_seconds, unusable
            )
            write_decisions(args.decisions_out, report.decisions)
        elif args.investigations is not None:
            report = evaluate_investigations(
                read_investigations(args.investigations),
                truths,
                SplitSelection(args.split),
                args.grace_seconds,
                unusable,
            )
        elif args.change_rankings is not None:
            report = evaluate_change_rankings(
                read_change_rankings(args.change_rankings),
                truths,
                SplitSelection(args.split),
                args.grace_seconds,
                unusable,
            )
        else:
            report = evaluate(
                read_judgments(args.judgments),
                truths,
                SplitSelection(args.split),
                args.grace_seconds,
                unusable,
                _read_run_scope(args.score_runs),
            )
    except (
        OSError,
        JudgmentError,
        GroundTruthError,
        ChangeRankingError,
        InvestigationError,
        KnowledgeError,
    ) as exc:
        print(f"input error: {exc}", file=sys.stderr)
        return EXIT_INPUT_ERROR
    text = json.dumps(report_to_dict(report), ensure_ascii=False, indent=2)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0
