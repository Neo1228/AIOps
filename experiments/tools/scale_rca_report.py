"""RCA 실행 결과 후처리 (EXP-0114): 결합 방식 생성, 하위 집합 분할, 비용·안정성 집계. 정답을 읽지 않는다(평가기가 읽음).

- `--combine a,b` : 방식 a의 순위 뒤에 b의 순위를 이어 붙인 결합 방식 `a+b` 생성 (a가 보류면 b만). 비용 = 합 (공유 입력 적재를
  중복 계산하므로 상한). 정답 비접촉이라 평가 전 순수 변환.
- `--subset trace|notrace` : 작업 디렉터리에 `traces.jsonl.gz` 있는 사례만 / 없는 사례만
- `--summary` : 방식별 비용(CPU ms, 지연 p50·p95·p99, 최대 RSS, 오류율, 보류율)과 입력 크기(span 수) 대비 지연 기울기

사용: uv run --project evaluation python experiments/tools/scale_rca_report.py --in main.jsonl --out out.jsonl --combine current,metric_anomaly
"""

from __future__ import annotations

import argparse
import json
import math
import statistics
from collections import defaultdict
from pathlib import Path

WORK = Path.home() / ".local/state/aiops/datasets/rcaeval-work"


def read(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def combine(records: list[dict], first: str, second: str) -> list[dict]:
    by_case: dict[str, dict[str, dict]] = defaultdict(dict)
    for record in records:
        by_case[record["case_id"]][record["method"]] = record
    combined = []
    for methods in by_case.values():
        if first not in methods or second not in methods:
            continue
        a, b = methods[first], methods[second]
        ranking = list(a["ranking"]) if not a["abstained"] else []
        ranking += [s for s in b["ranking"] if s not in ranking and not b["abstained"]]
        combined.append(
            {
                **a,
                "method": f"{first}+{second}",
                "ranking": ranking,
                "abstained": not ranking,
                "total_ms": round(a["total_ms"] + b["total_ms"], 3),
                "cpu_ms": round(a["cpu_ms"] + b["cpu_ms"], 3),
                "error": a["error"] or b["error"],
            }
        )
    return combined


def percentile(values: list[float], q: float) -> float:
    ordered = sorted(values)
    return ordered[max(1, math.ceil(q / 100 * len(ordered))) - 1]


def summary(records: list[dict]) -> dict[str, dict]:
    by_method: dict[str, list[dict]] = defaultdict(list)
    for record in records:
        by_method[f"{record['method']}@{record['mode']}"].append(record)
    result = {}
    for key, rows in sorted(by_method.items()):
        totals = [r["total_ms"] for r in rows]
        spans = [r["spans"] for r in rows if r["spans"] > 0]
        with_spans = [r["total_ms"] for r in rows if r["spans"] > 0]
        slope = None
        if len(spans) > 3 and len(set(spans)) > 1:
            mean_x, mean_y = statistics.fmean(spans), statistics.fmean(with_spans)
            denominator = sum((x - mean_x) ** 2 for x in spans)
            slope = (
                sum((x - mean_x) * (y - mean_y) for x, y in zip(spans, with_spans, strict=True)) / denominator
            )
        result[key] = {
            "cases": len(rows),
            "abstain_rate": round(sum(r["abstained"] for r in rows) / len(rows), 4),
            "error_rate": round(sum(1 for r in rows if r["error"]) / len(rows), 4),
            "latency_ms": {
                "p50": round(percentile(totals, 50), 2),
                "p95": round(percentile(totals, 95), 2),
                "p99": round(percentile(totals, 99), 2),
                "max": round(max(totals), 2),
            },
            "cpu_ms_mean": round(statistics.fmean(r["cpu_ms"] for r in rows), 2),
            "peak_rss_mib_max": round(max(r["peak_rss_kib"] for r in rows) / 1024, 1),
            "traced_cases": len(spans),
            "spans_median": int(statistics.median(spans)) if spans else None,
            "ms_per_1k_spans_slope": round(slope * 1000, 3) if slope is not None else None,
        }
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--in", dest="source", type=Path, nargs="+", required=True)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--combine", action="append", default=[])
    parser.add_argument("--subset", choices=("trace", "notrace"))
    parser.add_argument("--only-methods", help="쉼표 구분 방식만 유지")
    parser.add_argument("--summary-out", type=Path)
    args = parser.parse_args()
    records = [r for path in args.source for r in read(path)]
    for spec in args.combine:
        first, second = spec.split(",")
        records += combine(records, first, second)
    if args.subset:
        wanted = args.subset == "trace"
        records = [r for r in records if (WORK / r["case_id"] / "traces.jsonl.gz").is_file() == wanted]
    if args.only_methods:
        keep = set(args.only_methods.split(","))
        records = [r for r in records if r["method"] in keep]
    if args.out:
        args.out.write_text(
            "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records), encoding="utf-8"
        )
    if args.summary_out:
        args.summary_out.write_text(json.dumps(summary(records), indent=1) + "\n", encoding="utf-8")
    print(f"records={len(records)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
