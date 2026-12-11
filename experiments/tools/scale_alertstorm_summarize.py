#!/usr/bin/env python3
"""EXP-0113 원시 결과 → 표 요약 (표준 라이브러리만).

python3 experiments/tools/scale_alertstorm_summarize.py docs/evidence/2026-12-12/alert-storm
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path


def pgbench_rows(root: Path) -> list[str]:
    rows = []
    for path in sorted((root / "pgbench").glob("*.pgbench")):
        text = path.read_text()
        tps = re.search(r"tps = ([\d.]+)", text)
        lat = re.search(r"latency average = ([\d.]+) ms", text)
        std = re.search(r"latency stddev = ([\d.]+) ms", text)
        lag = re.search(r"schedule lag: avg ([\d.]+) \(max ([\d.]+)\) ms", text)
        done = re.search(r"number of transactions actually processed: (\d+)", text)
        failed = re.search(r"number of failed transactions: (\d+)", text)
        cpus, mems = [], []
        stats = path.with_suffix(".stats")
        if stats.exists():
            for line in re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "\n", stats.read_text()).splitlines():
                m = re.match(r"([\d.]+)%\|([\d.]+)(MiB|GiB)", line.strip())
                if m:
                    cpus.append(float(m.group(1)))
                    mems.append(float(m.group(2)) * (1024 if m.group(3) == "GiB" else 1))
        extra = {}
        js = path.with_suffix(".json")
        if js.exists() and js.read_text().strip():
            extra = json.loads(js.read_text().splitlines()[0])
        vac = path.with_suffix(".json.vacuum")
        vac_s, dead_after = "", ""
        if vac.exists():
            lines = vac.read_text().splitlines()
            vac_s = lines[0].split("=")[-1] if lines else ""
            if len(lines) > 1:
                dead_after = str(json.loads(lines[1]).get("dead_after", ""))
        samples = path.with_suffix(".samples")
        locks = 0
        if samples.exists():
            for line in samples.read_text().splitlines():
                bits = line.split("|")
                if len(bits) >= 2 and bits[1].strip().isdigit():
                    locks = max(locks, int(bits[1]))
        rows.append(
            f"| {path.stem.removeprefix('pgbench-')} | {tps.group(1) if tps else ''} | {done.group(1) if done else ''} "
            f"| {failed.group(1) if failed else ''} | {lat.group(1) if lat else ''} / {std.group(1) if std else ''} "
            f"| {lag.group(1) + ' / ' + lag.group(2) if lag else ''} | {max(cpus) if cpus else ''} | {max(mems) if mems else ''} "
            f"| {locks} | {extra.get('dead_job', '')} | {vac_s} | {dead_after} | {extra.get('wal_bytes', '')} "
            f"| {extra.get('deadlocks', '')} |"
        )
    return rows


def python_rows(root: Path) -> list[str]:
    rows = []
    for path in sorted(root.glob("*.json")):
        if path.name == "dataset-summary.json":
            continue
        d = json.loads(path.read_text())
        if "intake" not in d:
            continue
        i, c, w, r = d["intake"], d["correctness"], d["worker"], d["resources"]
        e2e = i["e2e_ms"]
        judged = d.get("e2e_judged_ms_p50_p95_p99") or ["", "", ""]
        res = "; ".join(
            f"{k.removeprefix('nrv-alertstorm-')} cpu {v['cpu_mean_pct']}/{v['cpu_max_pct']} mem {v['mem_max_mib']}"
            for k, v in r.items()
        )
        rows.append(
            f"| {path.stem} | {d['offered_rate_mean']:.0f} | {i['accepted']} | {i['accepted_rate_per_s']} | {e2e['p50']} / {e2e['p95']} / {e2e['p99']} "
            f"| {d['drain']['drain_s_after_offer_end']} | {c['judged']} / {c['alerts_stored']} | {c['lost_vs_stored']} "
            f"| {c['groups']} / {c['expected_groups']} | {c['ground_truth_incidents(app,window)']} | {c['duplicate_full_analyses']} "
            f"| {judged[1]} / {judged[2]} | {w['claim_ms_p95']} | {d['queue']['backlog_max']} | {d['queue']['lock_waits_max']} | {res} |"
        )
    return rows


def main() -> int:
    root = Path(sys.argv[1])
    print(
        "## pgbench\n| 실행 | tps | 처리 | 실패 | 지연 평균/표준편차 ms | 스케줄 지연 평균/최대 ms | CPU 최대 % | 메모리 최대 MiB | Lock 대기 최대 | job 죽은 튜플 | vacuum s | vacuum 후 죽은 튜플 | WAL B | 교착 |"
    )
    print("\n".join(pgbench_rows(root)))
    print(
        "\n## python 하네스\n| 실행 | 제안 속도 | 수용 | 수용률/s | e2e p50/p95/p99 ms | 배수 s | 판정/저장 | 유실 | 그룹/기대 | 정답 장애 | 중복 FULL | 판정 지연 p95/p99 ms | 획득 p95 ms | 적체 최대 | Lock 최대 | 자원 |"
    )
    print("\n".join(python_rows(root)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
