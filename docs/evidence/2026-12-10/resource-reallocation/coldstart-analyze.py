#!/usr/bin/env python3
"""EXP-0102: docker events(JSONL)와 docker stats 표본(TSV)에서 서비스별 콜드 스타트 시간·초기 메모리 최대를 계산한다.

사용: python3 coldstart-analyze.py --events <events.jsonl> --stats <stats.tsv> [--window 300] [--prefix aiops-]
출력(TSV, stdout): name, create_s, start_s, healthy_s, start_to_healthy_s, peak_mib_5min, samples
시각 기준 0 = 첫 aiops 컨테이너 create 이벤트
"""

import argparse
import collections
import json
import re


def parse_mib(text):
    value = text.split("/")[0].strip()
    match = re.match(r"([0-9.]+)([KMG]i?B)", value)
    number, unit = float(match.group(1)), match.group(2)
    return number * {"KiB": 1 / 1024, "MiB": 1, "GiB": 1024, "kB": 1 / 1024, "MB": 1, "GB": 1024}[unit]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--events", required=True)
    parser.add_argument("--stats", required=True)
    parser.add_argument("--window", type=int, default=300)
    parser.add_argument("--prefix", default="aiops-")
    args = parser.parse_args()

    marks = collections.defaultdict(dict)
    first_create = None
    with open(args.events) as handle:
        for line in handle:
            event = json.loads(line)
            name = event.get("Actor", {}).get("Attributes", {}).get("name", "")
            if not name.startswith(args.prefix):
                continue
            status = event.get("status") or event.get("Action", "")
            when = event["timeNano"] / 1e9
            if status == "create" and first_create is None:
                first_create = when
            if status == "create":
                marks[name].setdefault("create", when)
            elif status == "start":
                marks[name].setdefault("start", when)
            elif status.startswith("health_status: healthy"):
                marks[name].setdefault("healthy", when)

    peaks = collections.defaultdict(list)
    from datetime import UTC, datetime

    with open(args.stats) as handle:
        for line in handle:
            parts = line.rstrip("\n").split("\t")
            if len(parts) < 3:
                continue
            when = datetime.strptime(parts[0], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC).timestamp()
            name = parts[1]
            start = marks.get(name, {}).get("start")
            if start is not None and when - start <= args.window:
                peaks[name].append(parse_mib(parts[2]))

    print(f"name\tcreate_s\tstart_s\thealthy_s\tstart_to_healthy_s\tpeak_mib_{args.window}s\tsamples")
    for name in sorted(marks, key=lambda n: marks[n].get("start", 1e18)):
        m = marks[name]

        def rel(key, marks=m):
            return f"{marks[key] - first_create:.1f}" if key in marks else "-"

        s2h = f"{m['healthy'] - m['start']:.1f}" if "healthy" in m and "start" in m else "-"
        samples = peaks.get(name, [])
        peak = f"{max(samples):.1f}" if samples else "-"
        print(f"{name}\t{rel('create')}\t{rel('start')}\t{rel('healthy')}\t{s2h}\t{peak}\t{len(samples)}")


if __name__ == "__main__":
    main()
