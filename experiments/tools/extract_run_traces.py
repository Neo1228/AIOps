"""기존 실행의 `traces.jsonl.gz` 보충 추출 (ADR-0014). 실행기와 같은 추출 함수(`aiops_experiments.run_traces`).

- 대상: `--runs-dir`의 `r-*` 실행 중 실행 구간 [started_at − 5 s, ended_at + 30 s]이 Collector 파일 범위 안인 실행
- 실행 시각: `run.json`, 없으면 정답 파일(`--ground-truth-dir`)의 `started_at`·`ended_at`
- 추가 전용: `traces.jsonl.gz`만 새로 기록. 이미 있으면 건너뜀, 다른 파일 변경·삭제 없음

사용:
    uv run --project experiments --locked python experiments/tools/extract_run_traces.py \\
      --runs-dir experiments/runs --ground-truth-dir evaluation/ground-truth --traces-dir infra/otel/output [run_id ...]

출력(TSV): run_id, 결과(extracted|exists|uncovered|no-times), span 수, 줄 수, gzip 바이트, 추출 초
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime
from pathlib import Path

from aiops_experiments.run_traces import (
    TRACE_FILE_NAME,
    TraceWindow,
    collector_trace_files,
    earliest_start_ns,
    extract_run_traces,
    latest_end_ns,
)
from aiops_experiments.timestamps import parse_timestamp


def run_times(run_dir: Path, ground_truth_dir: Path) -> tuple[datetime, datetime] | None:
    candidates = (
        run_dir / "run.json",
        run_dir / f"{run_dir.name}.json",
        ground_truth_dir / f"{run_dir.name}.json",
    )
    for path in candidates:
        if not path.is_file():
            continue
        document = json.loads(path.read_text(encoding="utf-8"))
        if document.get("started_at") and document.get("ended_at"):
            return parse_timestamp(document["started_at"]), parse_timestamp(document["ended_at"])
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="기존 실행의 실행별 trace 보충 추출")
    parser.add_argument("run_ids", nargs="*", help="대상 실행(기본: --runs-dir의 r-* 전부)")
    parser.add_argument("--runs-dir", type=Path, default=Path("experiments/runs"))
    parser.add_argument("--ground-truth-dir", type=Path, default=Path("evaluation/ground-truth"))
    parser.add_argument("--traces-dir", type=Path, default=Path("infra/otel/output"))
    args = parser.parse_args(argv)

    sources = collector_trace_files(args.traces_dir)
    if not sources:
        print(f"no collector trace file in {args.traces_dir}", file=sys.stderr)
        return 2
    first, last = earliest_start_ns(sources[0]), latest_end_ns(sources[-1])
    if first is None or last is None:
        print("collector trace files hold no spans", file=sys.stderr)
        return 2
    print(f"# sources={','.join(str(p) for p in sources)} first_start_ns={first} last_end_ns={last}")
    print("run_id\tresult\tspans\tlines\tgzip_bytes\tseconds")
    run_dirs = (
        [args.runs_dir / run_id for run_id in args.run_ids]
        if args.run_ids
        else sorted(p for p in args.runs_dir.glob("r-*") if p.is_dir())
    )
    for run_dir in run_dirs:
        times = run_times(run_dir, args.ground_truth_dir)
        if times is None:
            print(f"{run_dir.name}\tno-times\t-\t-\t-\t-")
            continue
        window = TraceWindow.for_run(*times)
        if (run_dir / TRACE_FILE_NAME).exists():
            print(f"{run_dir.name}\texists\t-\t-\t-\t-")
            continue
        if not (first <= window.start_ns and window.end_ns <= last):
            print(f"{run_dir.name}\tuncovered\t-\t-\t-\t-")
            continue
        began = time.monotonic()
        result = extract_run_traces(sources, window, run_dir / TRACE_FILE_NAME)
        seconds = time.monotonic() - began
        print(
            f"{run_dir.name}\textracted\t{result.spans}\t{result.lines}\t{result.bytes_written}\t{seconds:.2f}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
