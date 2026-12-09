#!/usr/bin/env python3
"""EXP-0096: Prometheus 이력에서 aiops-* 컨테이너 메모리·CPU 분포를 수집한다.

사용: python3 docs/evidence/2026-12-09/resource-limits/collect.py --out <dir> [--start <epoch>] [--end <epoch>] [--tag <label>]
산출: <out>/raw-<tag>-<지표>.json (Prometheus query_range 원본 응답), <out>/summary-<tag>.tsv (컨테이너별 분포)
"""

import argparse
import json
import statistics
import time
import urllib.parse
import urllib.request

PROMETHEUS = "http://127.0.0.1:19090"
STEP = 15

QUERIES = {
    "working-set": 'container_memory_working_set_bytes{job="cadvisor",name=~"aiops-.+"}',
    "cpu-cores": 'rate(container_cpu_usage_seconds_total{job="cadvisor",name=~"aiops-.+"}[1m])',
    "throttled-ratio": (
        'rate(container_cpu_cfs_throttled_periods_total{job="cadvisor",name=~"aiops-.+"}[1m])'
        '/ rate(container_cpu_cfs_periods_total{job="cadvisor",name=~"aiops-.+"}[1m])'
    ),
}


def query_range(expression, start, end):
    params = urllib.parse.urlencode({"query": expression, "start": start, "end": end, "step": STEP})
    with urllib.request.urlopen(f"{PROMETHEUS}/api/v1/query_range?{params}", timeout=60) as response:
        return json.loads(response.read())


def percentile(values, ratio):
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(round(ratio * (len(ordered) - 1))))]


def series_by_name(response):
    """컨테이너 재생성으로 id 라벨이 달라진 시계열을 name 기준으로 합친다."""
    merged = {}
    for item in response["data"]["result"]:
        values = [float(point[1]) for point in item["values"] if point[1] != "NaN"]
        merged.setdefault(item["metric"]["name"], []).extend(values)
    return merged


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", required=True)
    parser.add_argument("--start", type=float, default=time.time() - 6 * 3600)
    parser.add_argument("--end", type=float, default=time.time())
    parser.add_argument("--tag", default="window")
    args = parser.parse_args()

    results = {}
    for label, expression in QUERIES.items():
        response = query_range(expression, args.start, args.end)
        with open(f"{args.out}/raw-{args.tag}-{label}.json", "w") as handle:
            json.dump(
                {"expression": expression, "start": args.start, "end": args.end, "step": STEP, **response},
                handle,
            )
        results[label] = series_by_name(response)

    mib = 1024 * 1024
    names = sorted(results["working-set"])
    with open(f"{args.out}/summary-{args.tag}.tsv", "w") as handle:
        handle.write(
            "name\tsamples\twss_p50_mib\twss_p95_mib\twss_max_mib\tcpu_p95_cores\tcpu_max_cores\tthrottled_max_ratio\n"
        )
        for name in names:
            wss = results["working-set"][name]
            cpu = results["cpu-cores"].get(name, [0.0])
            throttled = results["throttled-ratio"].get(name, [0.0])
            handle.write(
                f"{name}\t{len(wss)}\t{statistics.median(wss) / mib:.1f}\t{percentile(wss, 0.95) / mib:.1f}\t{max(wss) / mib:.1f}"
                f"\t{percentile(cpu, 0.95):.3f}\t{max(cpu):.3f}\t{max(throttled):.3f}\n"
            )


if __name__ == "__main__":
    main()
