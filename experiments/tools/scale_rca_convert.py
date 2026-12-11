"""RCAEval 사례 → Incident Intelligence 입력 형식 변환 (EXP-0114). 관측과 정답을 분리해 쓴다.

관측(작업 디렉터리 `~/.local/state/aiops/datasets/rcaeval-work/<case_id>/`, 분석 경로가 읽는 것):
  - `metrics.csv.gz`  서비스·종류별 시계열 (1초 간격, 열 `<서비스>_<종류>`), 원본 열 그대로
  - `traces.jsonl.gz` OTLP JSON (`OtlpTraceFileReader`가 읽는 형식, 경보 시각 주변 `[-150 s, +300 s]`만, RE2-OB·TT·RE3-OB·TT 일부)
  - `meta.json`       `{"case_id", "alert_time", "step_seconds", "system_kind"}` (경보 시각 = 데이터셋 표준 입력인 이상 감지 시각)
정답(`evaluation/external/rcaeval/labels.tsv`, 분석 코드는 읽지 않음, R4): 사례 id ↔ 근본 원인 서비스·결함 종류·분리.
사례 id는 원본 디렉터리 이름(정답을 포함)의 해시이며, 작업 디렉터리 안에 원인 서비스·결함 이름이 없다.

분리(PROJECT.md §13.1): 같은 결함의 단순 변형(같은 시스템·서비스·결함의 반복 1~5회차)이 학습·평가 양쪽에 걸리지 않도록
**결함 종류 단위**로 분리한다. 규칙 기반 분석은 학습 단계가 없어 train = 규칙·임계 조정 열람 가능 범위, eval = 조정 후 1회 채점.
  - RE1·RE2 (cpu, mem, disk, delay, loss, socket): train = cpu·mem·delay, eval = disk·loss·socket
  - RE3 (코드 수준 f1~f5): train = f1·f2, eval = f3·f4·f5

사용: uv run --no-project --with pyarrow --with pandas python experiments/tools/scale_rca_convert.py [--limit N]
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import sys
from pathlib import Path

import pandas as pd

DATA = Path.home() / ".local/state/aiops/datasets/rcaeval"
WORK = Path.home() / ".local/state/aiops/datasets/rcaeval-work"
LABELS = Path(__file__).resolve().parents[2] / "evaluation/external/rcaeval/labels.tsv"
TRACE_BEFORE_S, TRACE_AFTER_S = 150, 300
SPANS_PER_DOCUMENT = 20_000
TRAIN_FAULTS = {"RE1": {"cpu", "mem", "delay"}, "RE2": {"cpu", "mem", "delay"}, "RE3": {"f1", "f2"}}
LABEL_HEADER = "case_id\tsuite\tsystem\tfault\troot_cause_service\trepetition\tinject_time\tsplit"


def case_id_of(case: str) -> str:
    return "rc-" + hashlib.sha256(f"rcaeval:{case}".encode()).hexdigest()[:10]


def split_of(suite: str, fault: str) -> str:
    return "train" if fault in TRAIN_FAULTS[suite] else "eval"


def span_documents(frame: pd.DataFrame) -> list[dict]:
    """RCAEval span 행 → OTLP JSON 문서. 상태 코드: 100 미만 = gRPC 코드(0 OK 외 ERROR), 100 이상 = HTTP 상태."""
    documents: list[dict] = []
    for start in range(0, len(frame), SPANS_PER_DOCUMENT):
        chunk = frame.iloc[start : start + SPANS_PER_DOCUMENT]
        by_service: dict[str, list[dict]] = {}
        for row in chunk.itertuples(index=False):
            parent = row.parentSpanID if isinstance(row.parentSpanID, str) and row.parentSpanID else None
            start_ns = int(row.startTime) * 1000
            span: dict = {
                "traceId": row.traceID,
                "spanId": row.spanID,
                "name": row.operationName if isinstance(row.operationName, str) else "",
                "kind": 2 if parent is None else 1,
                "startTimeUnixNano": str(start_ns),
                "endTimeUnixNano": str(start_ns + int(row.duration) * 1000),
            }
            if parent is not None:
                span["parentSpanId"] = parent
            code = None if pd.isna(row.statusCode) else int(row.statusCode)
            if code is not None:
                if code >= 100:
                    span["attributes"] = [
                        {"key": "http.response.status_code", "value": {"intValue": str(code)}}
                    ]
                    if code >= 500:
                        span["status"] = {"code": 2}
                else:
                    span["attributes"] = [{"key": "rpc.grpc.status_code", "value": {"intValue": str(code)}}]
                    if code != 0:
                        span["status"] = {"code": 2, "message": f"grpc_status_{code}"}
            by_service.setdefault(str(row.serviceName), []).append(span)
        documents.append(
            {
                "resourceSpans": [
                    {
                        "resource": {"attributes": [{"key": "service.name", "value": {"stringValue": name}}]},
                        "scopeSpans": [{"spans": spans}],
                    }
                    for name, spans in by_service.items()
                ]
            }
        )
    return documents


def metric_services(columns) -> set[str]:
    return {name.rsplit("_", 1)[0] for name in columns if name != "time"}


def align_service_names(frame: pd.DataFrame, services: set[str]) -> pd.DataFrame:
    """trace 서비스 이름 → 지표 열 접두사 (예: `frontendservice` → `frontend`). 정확히 하나로 대응될 때만 변경."""
    mapping = {}
    for name in frame.serviceName.dropna().unique():
        if name in services:
            continue
        stripped = name.removesuffix("service")
        if stripped in services:
            mapping[name] = stripped
    return frame.replace({"serviceName": mapping}) if mapping else frame


def convert_case(row, out_root: Path) -> dict[str, object]:
    case_dir = DATA / row.case
    case_id = case_id_of(row.case)
    target = out_root / case_id
    target.mkdir(parents=True, exist_ok=True)
    metrics = pd.read_parquet(case_dir / "metrics.parquet")
    metrics.to_csv(target / "metrics.csv.gz", index=False, compression="gzip")
    alert_time = int(row.inject_time)
    spans = 0
    traces_path = case_dir / "traces.parquet"
    if traces_path.exists():
        frame = align_service_names(pd.read_parquet(traces_path), metric_services(metrics.columns))
        low, high = (alert_time - TRACE_BEFORE_S) * 10**6, (alert_time + TRACE_AFTER_S) * 10**6
        frame = frame[(frame.startTime >= low) & (frame.startTime <= high)].sort_values("startTime")
        spans = len(frame)
        with gzip.open(target / "traces.jsonl.gz", "wt", encoding="utf-8", compresslevel=3) as handle:
            for document in span_documents(frame):
                handle.write(json.dumps(document, separators=(",", ":")) + "\n")
    meta = {"case_id": case_id, "alert_time": alert_time, "step_seconds": 1, "system_kind": str(row.system)}
    (target / "meta.json").write_text(json.dumps(meta))
    return {"case_id": case_id, "spans": spans}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=0, help="디버그: 앞 N건만")
    parser.add_argument("--with-traces-only", action="store_true", help="trace 있는 사례만")
    args = parser.parse_args()
    index = pd.read_parquet(DATA / "cases.parquet")
    rows = [
        r
        for r in index.itertuples()
        if (DATA / r.case / "metrics.parquet").exists()
        and (not args.with_traces_only or (DATA / r.case / "traces.parquet").exists())
    ]
    if args.limit:
        rows = rows[: args.limit]
    WORK.mkdir(parents=True, exist_ok=True)
    LABELS.parent.mkdir(parents=True, exist_ok=True)
    label_lines = [LABEL_HEADER]
    total_spans = 0
    for number, row in enumerate(rows, start=1):
        result = convert_case(row, WORK)
        total_spans += int(result["spans"])
        label_lines.append(
            "\t".join(
                [
                    str(result["case_id"]),
                    row.suite,
                    row.system,
                    row.fault,
                    row.root_cause_service,
                    str(row.repetition),
                    str(int(row.inject_time)),
                    split_of(row.suite, row.fault),
                ]
            )
        )
        if number % 50 == 0:
            print(f"converted {number}/{len(rows)}", file=sys.stderr)
    if not args.limit:
        LABELS.write_text("\n".join(label_lines) + "\n")
    print(f"cases={len(rows)} spans={total_spans} labels={LABELS}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
