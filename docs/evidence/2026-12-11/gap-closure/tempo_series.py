#!/usr/bin/env python3
"""EXP-0106: Prometheus query_range로 Tempo 지표 구간 추출. 사용: tempo_series.py --start <epoch> --end <epoch> --tag <label> [--step 15]
산출: raw-<tag>-<지표>.json(원본), summary-<tag>.txt(min/p50/p95/max, 주기 급등 횟수)."""

import argparse
import json
import statistics
import urllib.parse
import urllib.request

PROMETHEUS = "http://127.0.0.1:19090"
NAME = 'name="aiops-tempo-1"'
QUERIES = {
    "working-set": f'container_memory_working_set_bytes{{job="cadvisor",{NAME}}}',
    "limit": f'container_spec_memory_limit_bytes{{job="cadvisor",{NAME}}}',
    "cpu-cores": f'rate(container_cpu_usage_seconds_total{{job="cadvisor",{NAME}}}[1m])',
    "ingest-spans-rate": "sum(rate(tempo_distributor_spans_received_total[1m]))",
    "ingest-bytes-rate": "sum(rate(tempo_distributor_bytes_received_total[1m]))",
    "live-traces": "sum(tempo_ingester_live_traces)",
    "blocks-flushed-rate": "sum(rate(tempo_ingester_blocks_flushed_total[5m]))",
    "blocklist-length": "sum(tempodb_blocklist_length)",
    "compaction-blocks-rate": "sum(rate(tempodb_compaction_blocks_total[5m]))",
    "go-heap-inuse": 'go_memstats_heap_inuse_bytes{job="tempo"}',
    "go-heap-sys": 'go_memstats_heap_sys_bytes{job="tempo"}',
    "go-next-gc": 'go_memstats_next_gc_bytes{job="tempo"}',
    "go-rss": 'process_resident_memory_bytes{job="tempo"}',
}


def query_range(expr, start, end, step):
    params = urllib.parse.urlencode({"query": expr, "start": start, "end": end, "step": step})
    with urllib.request.urlopen(f"{PROMETHEUS}/api/v1/query_range?{params}", timeout=120) as r:
        return json.loads(r.read())


def pct(values, ratio):
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, round(ratio * (len(ordered) - 1)))]


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--start", type=float, required=True)
    p.add_argument("--end", type=float, required=True)
    p.add_argument("--tag", required=True)
    p.add_argument("--step", type=int, default=15)
    a = p.parse_args()
    lines = [f"tag={a.tag} start={a.start} end={a.end} step={a.step}s"]
    for key, expr in QUERIES.items():
        response = query_range(expr, a.start, a.end, a.step)
        with open(f"raw-{a.tag}-{key}.json", "w") as f:
            json.dump(response, f)
        values = [float(v[1]) for s in response["data"]["result"] for v in s["values"] if v[1] != "NaN"]
        if not values:
            lines.append(f"{key}\tn=0")
            continue
        scale = (
            1 / 1048576
            if key in ("working-set", "limit", "go-heap-inuse", "go-heap-sys", "go-next-gc", "go-rss")
            else 1
        )
        lines.append(
            f"{key}\tn={len(values)}\tmin={min(values) * scale:.3f}\tp50={statistics.median(values) * scale:.3f}"
            f"\tp95={pct(values, 0.95) * scale:.3f}\tmax={max(values) * scale:.3f}"
        )
    open(f"summary-{a.tag}.txt", "w").write("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
