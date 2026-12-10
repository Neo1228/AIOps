#!/usr/bin/env python3
"""EXP-0106: 가동 중인 aiops-tempo-1에 `POST /flush`(ingester head block cut 강제)를 보내고 working set·heap을 1초 간격 표본.
사용: flush_probe.py --tag <이름> [--seconds 120] [--no-flush]
산출: flush-<tag>.tsv (t_s, working_set_mib=cgroup memory.current-inactive_file, heap_inuse_mib, heap_sys_mib, rss_mib, next_gc_mib)"""

import argparse
import re
import subprocess
import time
import urllib.request

C = "aiops-tempo-1"


def cg():
    out = subprocess.run(
        [
            "docker",
            "exec",
            C,
            "sh",
            "-c",
            "cat /sys/fs/cgroup/memory.current; grep -E '^inactive_file ' /sys/fs/cgroup/memory.stat",
        ],
        capture_output=True,
        text=True,
    ).stdout.split()
    return (int(out[0]) - int(out[2])) / 1048576


def metrics():
    t = urllib.request.urlopen("http://127.0.0.1:3200/metrics", timeout=5).read().decode()

    def g(n):
        return float(re.search(rf"^{n} ([0-9.e+-]+)$", t, re.M).group(1)) / 1048576

    return [
        g("go_memstats_heap_inuse_bytes"),
        g("go_memstats_heap_sys_bytes"),
        g("process_resident_memory_bytes"),
        g("go_memstats_next_gc_bytes"),
    ]


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--tag", required=True)
    p.add_argument("--seconds", type=int, default=120)
    p.add_argument("--no-flush", action="store_true")
    p.add_argument("--flush-at", type=float, default=5)
    a = p.parse_args()
    t0 = time.time()
    rows = ["t_s\tworking_set_mib\theap_inuse_mib\theap_sys_mib\trss_mib\tnext_gc_mib"]
    flushed = a.no_flush
    peak = 0.0
    while time.time() - t0 < a.seconds:
        if not flushed and time.time() - t0 >= a.flush_at:
            req = urllib.request.Request("http://127.0.0.1:3200/flush", method="POST")
            print(
                "flush http", urllib.request.urlopen(req, timeout=10).status, f"at t={time.time() - t0:.1f}s"
            )
            flushed = True
        ws = cg()
        peak = max(peak, ws)
        rows.append("\t".join(f"{x:.1f}" for x in (time.time() - t0, ws, *metrics())))
        time.sleep(1)
    open(f"flush-{a.tag}.tsv", "w").write("\n".join(rows) + "\n")
    print(f"{a.tag}: peak_working_set_mib={peak:.1f} start_mib={float(rows[1].split(chr(9))[1]):.1f}")


if __name__ == "__main__":
    main()
