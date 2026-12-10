#!/usr/bin/env python3
"""EXP-0102: Prometheus(cAdvisor) 구간 요약. 컨테이너별 working set p50/p95/max, CPU 사용 초(구간 증가량), CPU p95 core, throttled 기간 비율.

사용: python3 prom-window.py --start <epoch> --end <epoch> --tag <label> --out <dir>
산출: <out>/raw-<tag>-<지표>.json(Prometheus query_range 원본), <out>/summary-<tag>.tsv
"""

import argparse
import json
import statistics
import urllib.parse
import urllib.request

PROMETHEUS = "http://127.0.0.1:19090"
STEP = 15
SEL = 'job="cadvisor",name=~"aiops-.+"'
QUERIES = {
    "working-set": f"container_memory_working_set_bytes{{{SEL}}}",
    "cpu-seconds": f"container_cpu_usage_seconds_total{{{SEL}}}",
    "cpu-cores": f"rate(container_cpu_usage_seconds_total{{{SEL}}}[1m])",
    "throttled-periods": f"container_cpu_cfs_throttled_periods_total{{{SEL}}}",
    "periods": f"container_cpu_cfs_periods_total{{{SEL}}}",
    "limit": f"container_spec_memory_limit_bytes{{{SEL}}}",
}


def query_range(expression, start, end):
    params = urllib.parse.urlencode({"query": expression, "start": start, "end": end, "step": STEP})
    with urllib.request.urlopen(f"{PROMETHEUS}/api/v1/query_range?{params}", timeout=60) as response:
        return json.loads(response.read())


def pct(values, ratio):
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(round(ratio * (len(ordered) - 1))))]


def by_name(response):
    merged = {}
    for item in response["data"]["result"]:
        merged.setdefault(item["metric"]["name"], []).extend(
            float(p[1]) for p in item["values"] if p[1] != "NaN"
        )
    return merged


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--start", type=float, required=True)
    parser.add_argument("--end", type=float, required=True)
    parser.add_argument("--tag", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    data = {}
    for label, expression in QUERIES.items():
        response = query_range(expression, args.start, args.end)
        with open(f"{args.out}/raw-{args.tag}-{label}.json", "w") as handle:
            json.dump(
                {"expression": expression, "start": args.start, "end": args.end, "step": STEP, **response},
                handle,
            )
        data[label] = by_name(response)
    mib = 1048576
    with open(f"{args.out}/summary-{args.tag}.tsv", "w") as handle:
        handle.write(
            "name\tsamples\twss_p50_mib\twss_p95_mib\twss_max_mib\tlimit_mib\tmax_over_limit\tcpu_seconds\tcpu_p95_cores\tcpu_max_cores\tthrottled_ratio\n"
        )
        for name in sorted(data["working-set"]):
            wss = data["working-set"][name]
            cpu_total = data["cpu-seconds"].get(name, [0.0])
            cores = data["cpu-cores"].get(name, [0.0])
            lim = max(data["limit"].get(name, [0.0])) / mib
            thr = data["throttled-periods"].get(name, [0.0])
            per = data["periods"].get(name, [0.0])
            ratio = (thr[-1] - thr[0]) / (per[-1] - per[0]) if per[-1] > per[0] else 0.0
            handle.write(
                f"{name}\t{len(wss)}\t{statistics.median(wss) / mib:.1f}\t{pct(wss, 0.95) / mib:.1f}\t{max(wss) / mib:.1f}\t{lim:.0f}"
                f"\t{(max(wss) / mib / lim if lim else 0):.3f}\t{cpu_total[-1] - cpu_total[0]:.2f}\t{pct(cores, 0.95):.3f}\t{max(cores):.3f}\t{ratio:.3f}\n"
            )


if __name__ == "__main__":
    main()
