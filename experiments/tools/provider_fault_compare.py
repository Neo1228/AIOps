"""제공자별 fault 시험 결과 비교: 결과 JSON과 요청 기록을 표로 집계.

사용:
    python3 experiments/tools/provider_fault_compare.py \
        openai=experiments/runs/p28o/p28o.json local=experiments/runs/p28l4/p28l4.json
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any


def load_run(path: Path) -> dict[str, Any]:
    document = json.loads(path.read_text(encoding="utf-8"))
    fault = document["faults_input"][0]
    metrics = document["metrics"]["faults"][0]
    requests_path = Path("experiments/runs") / fault["run_id"] / "load.jsonl"
    rows = [json.loads(line) for line in requests_path.read_text(encoding="utf-8").splitlines() if line]
    latencies = sorted(row["latency_ms"] for row in rows)
    statuses: dict[int, int] = {}
    for row in rows:
        statuses[row["status"]] = statuses.get(row["status"], 0) + 1
    return {
        "run_id": fault["run_id"],
        "mttd": metrics.get("mttd_seconds"),
        "mttr": metrics.get("mttr_seconds"),
        "pages": metrics.get("human_pages"),
        "incidents": metrics.get("fault_incidents"),
        "flags": ", ".join(metrics.get("validity_flags") or []) or "-",
        "requests": len(rows),
        "success": statuses.get(201, 0),
        "failure": sum(count for status, count in statuses.items() if status >= 400),
        "p50": round(latencies[len(latencies) // 2], 1) if latencies else 0.0,
        "p95": round(latencies[int(len(latencies) * 0.95)], 1) if latencies else 0.0,
        "remediations": ", ".join(
            f"{item['runbook']}:{item['state']}" for item in metrics.get("remediations", [])
        )
        or "-",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results", nargs="+", help="label=path 형식 2개 이상")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    rows = []
    for item in args.results:
        label, _, path = item.partition("=")
        if not path:
            raise SystemExit(f"label=path 형식 필요: {item}")
        rows.append((label, load_run(Path(path))))
    columns = [
        ("run", "run_id"),
        ("요청", "requests"),
        ("성공", "success"),
        ("실패", "failure"),
        ("p50 ms", "p50"),
        ("p95 ms", "p95"),
        ("MTTD s", "mttd"),
        ("MTTR s", "mttr"),
        ("호출", "pages"),
        ("Incident", "incidents"),
        ("조치", "remediations"),
        ("플래그", "flags"),
    ]
    header = "| 제공자 | " + " | ".join(name for name, _ in columns) + " |"
    divider = "| --- |" + " --- |" * len(columns)
    lines = [header, divider]
    for label, data in rows:
        values = []
        for _, key in columns:
            value = data[key]
            values.append("-" if value is None else str(value))
        lines.append(f"| {label} | " + " | ".join(values) + " |")
    table = "\n".join(lines)
    if args.out:
        args.out.write_text(table + "\n", encoding="utf-8")
    print(table)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
