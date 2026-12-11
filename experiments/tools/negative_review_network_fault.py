"""EXP-0109 측정 4: 네트워크 수준 장애를 만드는 방법 4종의 클라이언트 관측 비교.

방법: (a) Toxiproxy 독성(latency·bandwidth·timeout·reset_peer·limit_data·slow_close), (b) `docker pause`(응답 정지),
(c) `docker network disconnect`(연결 끊김), (d) tc netem 사이드카(지연·손실). 대상은 일회용 PostgreSQL(nrv-pg)과
일회용 Toxiproxy 컨테이너뿐이며 운영 스택은 건드리지 않는다.
클라이언트: psycopg 연결 1개로 `SELECT` 반복(질의 지연), 오류 종류·감지 시간 기록.

사용: uv run --project intelligence python experiments/tools/negative_review_network_fault.py --out <디렉터리>
"""

import argparse
import json
import statistics
import subprocess
import time
import urllib.request
from pathlib import Path

import psycopg

API = "http://127.0.0.1:18474"
PROXY_PORT = 15440
DSN = f"postgresql://postgres:nrv@127.0.0.1:{PROXY_PORT}/postgres?connect_timeout=3&sslmode=disable"
NET = "nrv-net"


def sh(command: str, check=True):
    return subprocess.run(command, shell=True, check=check, capture_output=True, text=True)


def api(method, path, body=None):
    request = urllib.request.Request(
        API + path,
        data=json.dumps(body).encode() if body is not None else None,
        method=method,
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=10) as response:
        raw = response.read()
        return json.loads(raw) if raw else {}


def percentile(values, q):
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, max(0, -(-len(ordered) * q // 100) - 1))]


def probe(label, n=60, query="SELECT 1", per_call_timeout=8.0, dsn=DSN):
    """연결 + n회 질의. 오류는 첫 발생 종류와 걸린 시간, 정상 질의 지연 분포."""
    result = {"scenario": label, "queries_ok": 0, "error": None, "error_after_s": None}
    started = time.perf_counter()
    latencies: list[float] = []
    try:
        connection = psycopg.connect(
            dsn, autocommit=True, options="-c statement_timeout=0", prepare_threshold=None
        )
        result["connect_s"] = round(time.perf_counter() - started, 3)
    except Exception as exc:  # noqa: BLE001 - 오류 종류가 관측 대상
        result["error"] = f"connect:{type(exc).__name__}"
        result["error_after_s"] = round(time.perf_counter() - started, 3)
        return result
    # 질의별 상한: 소켓 수준 하드 상한을 위해 별도 스레드 대신 짧은 반복과 전체 상한 사용
    deadline = time.perf_counter() + per_call_timeout * 2
    for _ in range(n):
        t0 = time.perf_counter()
        try:
            connection.execute(query).fetchall()
            latencies.append((time.perf_counter() - t0) * 1000)
            result["queries_ok"] += 1
        except Exception as exc:  # noqa: BLE001
            result["error"] = f"query:{type(exc).__name__}"
            result["error_after_s"] = round(time.perf_counter() - t0, 3)
            break
        if time.perf_counter() > deadline:
            result["error"] = "loop-deadline"
            break
    if latencies:
        result["latency_ms_p50"] = round(statistics.median(latencies), 2)
        result["latency_ms_p95"] = round(percentile(latencies, 95), 2)
    try:
        connection.close()
    except Exception:  # noqa: BLE001
        pass
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)

    sh(f"docker network create {NET} >/dev/null 2>&1 || true")
    sh(f"docker network connect {NET} nrv-pg >/dev/null 2>&1 || true")
    sh("docker rm -f nrv-toxi >/dev/null 2>&1 || true")
    sh(
        f"docker run -d --name nrv-toxi --memory 64m --network {NET} -p 127.0.0.1:18474:8474 -p 127.0.0.1:{PROXY_PORT}:{PROXY_PORT} "
        "ghcr.io/shopify/toxiproxy:2.12.0 >/dev/null"
    )
    time.sleep(2)
    api(
        "POST",
        "/proxies",
        {"name": "pg", "listen": f"0.0.0.0:{PROXY_PORT}", "upstream": "nrv-pg:5432", "enabled": True},
    )
    results = []
    try:
        results.append(probe("direct-via-proxy-no-toxic"))
        direct = probe(
            "direct-no-proxy",
            dsn="postgresql://postgres:nrv@127.0.0.1:15439/postgres?connect_timeout=3&sslmode=disable",
        )
        results.append(direct)

        def toxic(name, kind, attributes, stream="downstream", label=None, **probe_kwargs):
            api(
                "POST",
                "/proxies/pg/toxics",
                {"name": name, "type": kind, "stream": stream, "toxicity": 1.0, "attributes": attributes},
            )
            try:
                results.append(probe(label or f"toxiproxy:{kind}:{attributes}", **probe_kwargs))
            finally:
                api("DELETE", f"/proxies/pg/toxics/{name}")

        toxic("lat", "latency", {"latency": 100, "jitter": 20})
        toxic("bw", "bandwidth", {"rate": 8}, query="SELECT repeat('x', 200000)", n=3)  # KB/s
        toxic("reset", "reset_peer", {"timeout": 300})
        toxic("limit", "limit_data", {"bytes": 200}, n=5, query="SELECT repeat('x', 2000)")
        toxic("slowclose", "slow_close", {"delay": 2000})
        toxic(
            "blackhole",
            "timeout",
            {"timeout": 0},
            per_call_timeout=4.0,
            n=3,
            label="toxiproxy:timeout:0(blackhole)",
        )

        # (b) docker pause: 서버 정지(프로세스 동결). 연결은 유지된 채 응답 없음
        connection = psycopg.connect(DSN, autocommit=True)
        connection.execute("SELECT 1").fetchall()
        sh("docker pause nrv-pg")
        t0 = time.perf_counter()
        try:
            import threading

            outcome = {}

            def run():
                try:
                    connection.execute("SELECT 1").fetchall()
                    outcome["r"] = "ok"
                except Exception as exc:  # noqa: BLE001
                    outcome["r"] = f"query:{type(exc).__name__}"

            thread = threading.Thread(target=run, daemon=True)
            thread.start()
            thread.join(10)
            results.append(
                {
                    "scenario": "docker pause (server frozen), established connection",
                    "error": outcome.get("r", "no-response-within-10s"),
                    "error_after_s": round(time.perf_counter() - t0, 3),
                }
            )
            results.append(probe("docker pause, new connection (connect_timeout=3)"))
        finally:
            sh("docker unpause nrv-pg")
        time.sleep(1)

        # (c) 네트워크 끊김
        sh(f"docker network disconnect {NET} nrv-pg")
        results.append(probe("docker network disconnect (proxy→upstream path cut), new connection"))
        sh(f"docker network connect {NET} nrv-pg")
        time.sleep(1)

        # (d) tc netem 사이드카: 서버 컨테이너 네트워크 네임스페이스에 지연·손실
        netem = sh(
            "docker run --rm --network container:nrv-pg --cap-add NET_ADMIN alpine:3.22 sh -c "
            "'apk add -q iproute2-tc >/dev/null 2>&1; for i in $(ls /sys/class/net | grep ^eth); do tc qdisc add dev $i root netem delay 100ms loss 5% && echo netem-ok-$i; done'",
            check=False,
        )
        results.append(
            {
                "scenario": "tc netem sidecar (delay 100ms loss 5% on all eth*)",
                "sidecar_exit": netem.returncode,
                "sidecar_output": (netem.stdout + netem.stderr).strip()[:300],
            }
        )
        if netem.returncode == 0:
            results.append(probe("tc netem delay100ms+loss5%: via proxy path"))
            sh(
                "docker run --rm --network container:nrv-pg --cap-add NET_ADMIN alpine:3.22 sh -c 'apk add -q iproute2-tc >/dev/null 2>&1; for i in $(ls /sys/class/net | grep ^eth); do tc qdisc del dev $i root; done'",
                check=False,
            )
    finally:
        sh("docker rm -f nrv-toxi >/dev/null 2>&1 || true")
        sh(f"docker network disconnect {NET} nrv-pg >/dev/null 2>&1 || true")
        sh(f"docker network rm {NET} >/dev/null 2>&1 || true")
        sh("docker unpause nrv-pg >/dev/null 2>&1 || true")
    (args.out / "network-fault.json").write_text(json.dumps(results, ensure_ascii=False, indent=2) + "\n")
    for row in results:
        print(json.dumps(row, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
