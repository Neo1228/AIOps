#!/usr/bin/env python3
"""알림 폭증 재생용 공개 데이터 가공 (EXP-0113).

입력(저장소 밖, 다운로드는 EXP-0113 manifest 참조):
- Azure Functions Invocation Trace 2021 (CC-BY 4.0): 호출 종료 시각·app·func·duration 1,980,951건, 14일
- Alibaba cluster-trace-microservices-v2022 `CallGraph_0.tar.gz`: 호출 그래프 13,332,356행

출력(저장소 밖 `~/.local/state/aiops/datasets/alertstorm-derived/`):
- `arrivals.npz`: 정렬된 도착 시각·app 색인·func 색인·지속 시간 (재생 시간축의 원천)
- `topology.npz`: 서비스 이름, 호출 간선(um → dm), 호출 수 (의존 위상의 원천)
- `summary.json`: 두 데이터의 구조 통계 (추적 대상 증거로 복사)

재생기(`scale_alertstorm_replay.py`)가 이 두 파일만 읽는다. 데이터 자체는 저장소에 넣지 않는다.

    uv run --with numpy --with pandas python experiments/tools/scale_alertstorm_dataset.py \
        --out docs/evidence/2026-12-12/alert-storm/dataset-summary.json
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd

DATASETS = Path.home() / ".local/state/aiops/datasets"
AZURE_TXT = DATASETS / "azure-functions-2021/AzureFunctionsInvocationTraceForTwoWeeksJan2021.txt"
ALIBABA_TGZ = DATASETS / "alibaba-ms-v2022/CallGraph_0.tar.gz"
DERIVED = DATASETS / "alertstorm-derived"
CALL_TYPES = {"rpc", "http", "mq"}  # 서비스 간 호출만 (db·mc는 상태 저장소 호출, 알림 전파 대상 아님)


def derive_arrivals() -> dict[str, object]:
    frame = pd.read_csv(AZURE_TXT)
    frame = frame.sort_values("end_timestamp", kind="stable").reset_index(drop=True)
    app_codes, app_names = pd.factorize(frame["app"])
    func_codes, _ = pd.factorize(frame["app"] + "/" + frame["func"])
    times = frame["end_timestamp"].to_numpy(dtype=np.float64)
    durations = frame["duration"].to_numpy(dtype=np.float32)
    DERIVED.mkdir(parents=True, exist_ok=True)
    np.savez(
        DERIVED / "arrivals.npz",
        t=times,
        app=app_codes.astype(np.int16),
        func=func_codes.astype(np.int16),
        duration=durations,
    )
    gaps = np.diff(times)
    out: dict[str, object] = {
        "source": "Azure Functions Invocation Trace 2021 (two weeks from 2021-01-31)",
        "rows": int(len(times)),
        "apps": int(len(app_names)),
        "funcs": int(func_codes.max() + 1),
        "span_seconds": float(times[-1] - times[0]),
        "mean_rate_per_s": float(len(times) / (times[-1] - times[0])),
        "interarrival": {
            "mean_s": float(gaps.mean()),
            "cv": float(gaps.std() / gaps.mean()),
            "p50_s": float(np.quantile(gaps, 0.5)),
            "p99_s": float(np.quantile(gaps, 0.99)),
            "zero_gap_fraction": float((gaps == 0).mean()),
        },
    }
    windows = {}
    for width in (1, 10, 60, 600, 3600):
        counts = np.bincount(((times - times[0]) // width).astype(np.int64))
        windows[str(width)] = {
            "mean": float(counts.mean()),
            "max": int(counts.max()),
            "peak_over_mean": float(counts.max() / counts.mean()),
            "index_of_dispersion": float(counts.var() / counts.mean()),
        }
    out["counts_by_window_s"] = windows
    shares = np.sort(np.bincount(app_codes))[::-1] / len(times)
    out["app_share_top5"] = [round(float(value), 4) for value in shares[:5]]
    out["apps_over_1pct"] = int((shares > 0.01).sum())
    return out


def derive_topology() -> dict[str, object]:
    command = ["tar", "-xzOf", str(ALIBABA_TGZ)]
    edges: dict[tuple[str, str], list[float]] = {}
    rows = 0
    types: dict[str, int] = {}
    with subprocess.Popen(command, stdout=subprocess.PIPE) as process:
        assert process.stdout is not None
        for chunk in pd.read_csv(
            process.stdout, usecols=["rpctype", "um", "dm", "rt"], chunksize=1_000_000, dtype=str
        ):
            rows += len(chunk)
            for kind, count in chunk["rpctype"].value_counts().items():
                types[str(kind)] = types.get(str(kind), 0) + int(count)
            chunk = chunk[chunk["rpctype"].isin(CALL_TYPES) & (chunk["um"] != chunk["dm"])]
            chunk = chunk.assign(rt=pd.to_numeric(chunk["rt"], errors="coerce").fillna(0.0))
            grouped = chunk.groupby(["um", "dm"])["rt"].agg(["count", "sum"])
            for (um, dm), row in grouped.iterrows():
                entry = edges.setdefault((um, dm), [0.0, 0.0])
                entry[0] += float(row["count"])
                entry[1] += float(row["sum"])
    names = sorted({name for pair in edges for name in pair})
    index = {name: number for number, name in enumerate(names)}
    um = np.array([index[a] for a, _ in edges], dtype=np.int32)
    dm = np.array([index[b] for _, b in edges], dtype=np.int32)
    count = np.array([value[0] for value in edges.values()], dtype=np.float64)
    rt_mean = np.array([value[1] / value[0] for value in edges.values()], dtype=np.float32)
    DERIVED.mkdir(parents=True, exist_ok=True)
    np.savez(
        DERIVED / "topology.npz",
        names=np.array(names),
        um=um,
        dm=dm,
        count=count,
        rt_mean=rt_mean,
    )
    callers = np.bincount(dm, minlength=len(names))
    callees = np.bincount(um, minlength=len(names))
    return {
        "source": "Alibaba cluster-trace-microservices-v2022 CallGraph_0 (first 180 s of day 0)",
        "rows": rows,
        "rpctype_rows": types,
        "services": len(names),
        "edges": int(len(edges)),
        "distinct_callers_per_service": _quantiles(callers[callers > 0]),
        "distinct_callees_per_service": _quantiles(callees[callees > 0]),
        "services_with_ge_3_callers": int((callers >= 3).sum()),
        "max_callers": int(callers.max()),
        "edge_call_count": _quantiles(count),
    }


def _quantiles(values: np.ndarray) -> dict[str, float]:
    return {
        "p50": float(np.quantile(values, 0.5)),
        "p90": float(np.quantile(values, 0.9)),
        "p99": float(np.quantile(values, 0.99)),
        "max": float(values.max()),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    summary = {"arrivals": derive_arrivals(), "topology": derive_topology()}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
