#!/usr/bin/env python3
"""EXP-0106: `make backup-now` 실행 중 백업 컨테이너(compose run 1회성) 메모리 표본.
사용 (저장소 루트에서): python3 docs/evidence/2026-12-11/gap-closure/backup_probe.py --run N --out <디렉터리>
표본: 1회성 컨테이너마다 cgroup v2 memory.current·memory.peak·memory.max를 docker exec로 읽음(약 0.2초 간격) + `docker stats --no-stream`(MemUsage).
산출: <out>/backup-run-N.tsv, 마지막 줄 peak 요약은 stdout."""

import argparse
import subprocess
import threading
import time

stop = threading.Event()
rows = []


def sh(*a):
    return subprocess.run(a, capture_output=True, text=True)


def cgroup_sampler(t0):
    while not stop.is_set():
        ids = sh("docker", "ps", "-q", "--filter", "label=com.docker.compose.oneoff=True").stdout.split()
        for cid in ids:
            r = sh(
                "docker",
                "exec",
                cid,
                "sh",
                "-c",
                "echo $(cat /sys/fs/cgroup/memory.current) $(cat /sys/fs/cgroup/memory.peak) $(cat /sys/fs/cgroup/memory.max)",
            )
            parts = r.stdout.split()
            name = sh("docker", "inspect", "-f", "{{.Name}}", cid).stdout.strip().lstrip("/")
            if len(parts) == 3:
                rows.append((time.time() - t0, "cgroup", name, *parts))


def stats_sampler(t0):
    while not stop.is_set():
        out = sh(
            "docker",
            "stats",
            "--no-stream",
            "--format",
            "{{.Name}}\t{{.MemUsage}}",
        ).stdout
        for line in out.splitlines():
            if "-run-" in line:
                name, usage = line.split("\t")
                rows.append((time.time() - t0, "stats", name, usage, "", ""))


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--run", type=int, required=True)
    p.add_argument("--out", required=True)
    a = p.parse_args()
    t0 = time.time()
    threads = [threading.Thread(target=f, args=(t0,), daemon=True) for f in (cgroup_sampler, stats_sampler)]
    for t in threads:
        t.start()
    result = subprocess.run(["make", "backup-now"], capture_output=True, text=True)
    stop.set()
    for t in threads:
        t.join(timeout=20)
    with open(f"{a.out}/backup-run-{a.run}.tsv", "w") as f:
        f.write("t_s\tsource\tcontainer\tcurrent_or_usage\tpeak_bytes\tmax_bytes\n")
        for r in rows:
            f.write("\t".join(f"{x:.2f}" if isinstance(x, float) else str(x) for x in r) + "\n")
    with open(f"{a.out}/backup-run-{a.run}.make.log", "w") as f:
        f.write(result.stdout + result.stderr)
    peaks = {}
    for _t, src, name, _cur, peak, mx in rows:
        if src == "cgroup":
            key = name.split("-run-")[0]
            peaks[key] = (max(peaks.get(key, (0, 0))[0], int(peak)), int(mx))
    print(f"run={a.run} make_exit={result.returncode} duration_s={time.time() - t0:.1f} samples={len(rows)}")
    for k, (pk, mx) in peaks.items():
        print(f"  {k}: peak={pk / 1048576:.2f} MiB limit={mx / 1048576:.0f} MiB ratio={pk / mx:.3f}")


if __name__ == "__main__":
    main()
