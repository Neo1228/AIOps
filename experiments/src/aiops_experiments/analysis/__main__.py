"""실행 결과 요약 CLI (평가 영역 도구).

uv run --project experiments python -m aiops_experiments.analysis r-20261127-1c5e [r-... ...]
"""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict
from pathlib import Path

from aiops_experiments.analysis.summary import aggregate_recovery, summarize_run
from aiops_experiments.analysis.traces import summarize_run_traces


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="실험 실행 결과 요약")
    parser.add_argument("run_ids", nargs="+")
    parser.add_argument("--root", type=Path, default=Path.cwd(), help="저장소 루트")
    parser.add_argument("--json", action="store_true", help="JSON 출력")
    parser.add_argument(
        "--traces",
        type=Path,
        default=None,
        help="OTel file exporter 출력(예: infra/otel/output/traces.jsonl). 단계별 엣지 오류 trace의 가장 깊은 오류 span 집계",
    )
    args = parser.parse_args(argv)

    summaries = [summarize_run(run_id, args.root) for run_id in args.run_ids]
    if args.json:
        print(
            json.dumps(
                {"runs": [asdict(s) for s in summaries], "recovery": aggregate_recovery(summaries)},
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0
    for summary in summaries:
        print(f"{summary.run_id} {summary.scenario_id} cleanup_verified={summary.cleanup_verified}")
        for phase in summary.phases:
            print(
                f"  {phase.name:<9} n={phase.requests:<4} success={phase.success_rate:<6} "
                f"p50={phase.p50_ms} p95={phase.p95_ms} errors={phase.error_codes}"
            )
        print(f"  recovery_seconds={summary.recovery_seconds}")
        if args.traces is not None:
            for phase in summarize_run_traces(summary.run_id, args.root, args.traces):
                print(
                    f"  trace {phase.phase:<9} edge={phase.edge_traces:<4} status={phase.edge_status} "
                    f"cause={phase.deepest_error_location}"
                )
    print(f"recovery: {aggregate_recovery(summaries)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
