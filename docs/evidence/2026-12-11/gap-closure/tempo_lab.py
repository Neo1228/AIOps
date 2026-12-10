#!/usr/bin/env python3
"""EXP-0106: 격리 Tempo(포트 13200/14318, tmpfs, 공유 스택 무관) 변형별 블록 cut 메모리 측정.
사용: tempo_lab.py --name <변형> --config <yaml> [--gomemlimit 1000MiB] [--seconds 420]
OTLP HTTP JSON으로 초당 `--rate` span 전송, 5초마다 docker stats working set·/metrics heap 기록 -> lab-<name>.tsv"""

import argparse
import json
import os
import re
import subprocess
import time
import urllib.request
import uuid

IMAGE = "grafana/tempo:2.6.1"


def sh(*a, **k):
    return subprocess.run(a, capture_output=True, text=True, **k)


def mib(text):
    m = re.match(r"([\d.]+)\s*(B|KiB|MiB|GiB)", text)
    return float(m.group(1)) * {"B": 1 / 1048576, "KiB": 1 / 1024, "MiB": 1, "GiB": 1024}[m.group(2)]


def metric(port, name):
    try:
        text = urllib.request.urlopen(f"http://127.0.0.1:{port}/metrics", timeout=3).read().decode()
    except Exception:
        return float("nan")
    m = re.search(rf"^{name} ([0-9.e+-]+)$", text, re.M)
    return float(m.group(1)) if m else float("nan")


def send(rate):
    now = time.time_ns()
    spans = []
    for _ in range(rate):
        spans.append(
            {
                "traceId": uuid.uuid4().hex,
                "spanId": uuid.uuid4().hex[:16],
                "name": "lab",
                "kind": 2,
                "startTimeUnixNano": str(now - 5_000_000),
                "endTimeUnixNano": str(now),
                "attributes": [{"key": "k", "value": {"stringValue": "v"}}],
            }
        )
    body = {
        "resourceSpans": [
            {
                "resource": {"attributes": [{"key": "service.name", "value": {"stringValue": "lab"}}]},
                "scopeSpans": [{"scope": {"name": "lab"}, "spans": spans}],
            }
        ]
    }
    req = urllib.request.Request(
        "http://127.0.0.1:14318/v1/traces", json.dumps(body).encode(), {"Content-Type": "application/json"}
    )
    try:
        urllib.request.urlopen(req, timeout=3).read()
    except Exception:
        pass


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--name", required=True)
    p.add_argument("--config", required=True)
    p.add_argument("--gomemlimit", default="1000MiB")
    p.add_argument("--seconds", type=int, default=420)
    p.add_argument("--rate", type=int, default=2)
    p.add_argument("--mem", default="1280m")
    a = p.parse_args()
    cname = "aiops-tempo-lab"
    sh("docker", "rm", "-f", cname)
    r = sh(
        "docker",
        "run",
        "-d",
        "--name",
        cname,
        "--memory",
        a.mem,
        "--tmpfs",
        "/var/tempo:rw,size=2g,mode=1777",
        "-e",
        f"GOMEMLIMIT={a.gomemlimit}",
        "-p",
        "127.0.0.1:13200:3200",
        "-p",
        "127.0.0.1:14318:4318",
        "-v",
        f"{os.path.abspath(a.config)}:/etc/tempo.yaml:ro",
        IMAGE,
        "-config.file=/etc/tempo.yaml",
    )
    assert r.returncode == 0, r.stderr
    time.sleep(3)
    for _ in range(60):
        if metric(13200, "go_goroutines") == metric(13200, "go_goroutines"):
            break
        time.sleep(1)
    start = time.time()
    rows = ["t_s\tworking_set_mib\theap_inuse_mib\trss_mib\tblocks_flushed\tlive_traces"]
    peak = 0.0
    last = 0
    while time.time() - start < a.seconds:
        send(a.rate)
        if time.time() - last >= 5:
            last = time.time()
            ws = mib(
                sh("docker", "stats", "--no-stream", "--format", "{{.MemUsage}}", cname)
                .stdout.split("/")[0]
                .strip()
            )
            peak = max(peak, ws)
            rows.append(
                "\t".join(
                    f"{x:.1f}"
                    for x in (
                        time.time() - start,
                        ws,
                        metric(13200, "go_memstats_heap_inuse_bytes") / 1048576,
                        metric(13200, "process_resident_memory_bytes") / 1048576,
                        metric(13200, "tempo_ingester_blocks_flushed_total"),
                        metric(13200, "tempo_ingester_live_traces"),
                    )
                )
            )
        time.sleep(1)
    open(f"lab-{a.name}.tsv", "w").write("\n".join(rows) + "\n")
    sh("docker", "rm", "-f", cname)
    print(f"{a.name}: peak_working_set_mib={peak:.1f} samples={len(rows) - 1}")


if __name__ == "__main__":
    main()
