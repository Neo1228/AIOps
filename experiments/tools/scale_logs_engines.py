"""EXP-0112 측정 3: 같은 코퍼스·같은 질의로 Qdrant(벡터)·OpenSearch(BM25)를 일회용 컨테이너에서 측정.

PostgreSQL `master` 표에서 지정 규모(tier)의 행을 읽어 같은 128차원 해시 TF-IDF 벡터와 원문을 적재한다.
  qdrant      코사인 HNSW(m=16, ef_construct=64, ef=100), 질의 p50/p95/p99(1·8·32 동시), 정확 검색 대비 recall
  opensearch  표준 분석기 BM25 `match`(OR), 같은 질의 집합의 hit@10

사용:
  uv run --project intelligence --with numpy python experiments/tools/scale_logs_engines.py qdrant 1m --out <디렉터리>
  uv run --project intelligence --with numpy python experiments/tools/scale_logs_engines.py opensearch 1m --out <디렉터리>
"""

import argparse
import json
import queue
import subprocess
import threading
import time
import urllib.request
from pathlib import Path

import psycopg
from scale_logs_common import SCALE_TIER, container_memory, load_average, load_embedder, summarize

PG_DSN = "postgresql://postgres:nrv@127.0.0.1:15470/postgres"
QDRANT = ("nrv-scalelogs-qdrant", 16333, "qdrant/qdrant:v1.14.1", "1g")
OPENSEARCH = ("nrv-scalelogs-os", 19200, "opensearchproject/opensearch:2.19.1", "1g")


def http(method: str, url: str, body=None, timeout=120):
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(
        url, data=data, method=method, headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read() or b"{}")


def start(container) -> None:
    name, port, image, mem = container
    cmd = ["docker", "run", "-d", "--rm", "--name", name, "-m", mem, "--memory-swap", mem, "--cpus", "4"]
    if "opensearch" in image:
        cmd += [
            "-e", "discovery.type=single-node", "-e", "DISABLE_SECURITY_PLUGIN=true",
            "-e", "DISABLE_INSTALL_DEMO_CONFIG=true", "-e", "OPENSEARCH_JAVA_OPTS=-Xms512m -Xmx512m",
            "-p", f"127.0.0.1:{port}:9200",
        ]  # fmt: skip
    else:
        cmd += ["-p", f"127.0.0.1:{port}:6333"]
    subprocess.run([*cmd, image], capture_output=True, text=True, check=True)
    for _ in range(120):
        try:
            http(
                "GET",
                f"http://127.0.0.1:{port}/" + ("_cluster/health" if "opensearch" in image else "collections"),
            )
            return
        except Exception:  # noqa: BLE001
            time.sleep(1)
    raise SystemExit("컨테이너 기동 실패")


def load_queries(embedder):
    out = [
        json.loads(x)
        for x in open(
            Path.home() / ".local/state/aiops/datasets/loghub2/derived/queries.jsonl", encoding="utf-8"
        )
    ]
    for q in out:
        q["vec"] = [float(x) for x in embedder.literal(q["text"])[1:-1].split(",")]
    return out


def run(fn, queries, conc, max_n, wall_cap, mem_name):
    work: queue.Queue = queue.Queue()
    for q in queries[:max_n]:
        work.put(q)
    lat: list[float] = []
    res: dict = {}
    err = [0]
    lock = threading.Lock()
    stop_at = time.time() + wall_cap
    mems: list[dict] = []
    stop = threading.Event()

    def sampler():
        while not stop.is_set():
            m = container_memory(mem_name)
            if m:
                mems.append(m)
            stop.wait(4)

    def worker():
        while time.time() < stop_at:
            try:
                q = work.get_nowait()
            except queue.Empty:
                break
            t0 = time.perf_counter()
            try:
                hits = fn(q)
                dt = (time.perf_counter() - t0) * 1000
                with lock:
                    lat.append(dt)
                    res[q["line"]] = hits
            except Exception:  # noqa: BLE001
                with lock:
                    err[0] += 1
                    lat.append((time.perf_counter() - t0) * 1000)

    threading.Thread(target=sampler, daemon=True).start()
    t0 = time.time()
    ths = [threading.Thread(target=worker) for _ in range(conc)]
    [t.start() for t in ths]
    [t.join() for t in ths]
    wall = time.time() - t0
    stop.set()
    s = summarize(lat, err[0], wall)
    if mems:
        s["mem_current_max_mib"] = max(m["current_mib"] for m in mems)
    return s, res


def hit10(res, queries):
    by = {q["line"]: q["gid"] for q in queries}
    n = sum(1 for line in res if any(g == by[line] for g in res[line]))
    return round(n / len(res), 4) if res else None


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("engine", choices=["qdrant", "opensearch"])
    p.add_argument("scale", choices=list(SCALE_TIER))
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--queries", type=int, default=300)
    p.add_argument("--wall-cap", type=int, default=30)
    p.add_argument("--keep", action="store_true")
    args = p.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    tier = SCALE_TIER[args.scale]
    embedder = load_embedder()
    queries = load_queries(embedder)
    result: dict = {"engine": args.engine, "scale": args.scale, "load_avg_start": load_average()}
    container = QDRANT if args.engine == "qdrant" else OPENSEARCH
    name, port = container[0], container[1]
    start(container)
    base = f"http://127.0.0.1:{port}"
    try:
        t0 = time.time()
        rows = 0
        with psycopg.connect(PG_DSN) as conn, conn.cursor(name="c") as cur:
            cur.itersize = 5000
            cur.execute(f"SELECT id, gid, tenant, content, emb::text FROM master WHERE tier <= {tier}")
            if args.engine == "qdrant":
                http("PUT", f"{base}/collections/logs", {
                    "vectors": {"size": 128, "distance": "Cosine"},
                    "hnsw_config": {"m": 16, "ef_construct": 64},
                    "optimizers_config": {"indexing_threshold": 20000},
                })  # fmt: skip
                batch = []
                for id_, gid, tenant, _content, emb in cur:
                    batch.append(
                        {"id": id_, "vector": json.loads(emb), "payload": {"gid": gid, "tenant": tenant}}
                    )
                    rows += 1
                    if len(batch) == 1000:
                        http("PUT", f"{base}/collections/logs/points?wait=true", {"points": batch}, 300)
                        batch = []
                if batch:
                    http("PUT", f"{base}/collections/logs/points?wait=true", {"points": batch}, 300)
            else:
                http("PUT", f"{base}/logs", {
                    "settings": {"number_of_shards": 1, "number_of_replicas": 0, "refresh_interval": "-1"},
                    "mappings": {"properties": {"gid": {"type": "integer"}, "content": {"type": "text"}}},
                })  # fmt: skip
                lines = []
                for id_, gid, _tenant, content, _emb in cur:
                    lines.append(json.dumps({"index": {"_id": id_}}))
                    lines.append(json.dumps({"gid": gid, "content": content}))
                    rows += 1
                    if len(lines) == 4000:
                        req = urllib.request.Request(
                            f"{base}/_bulk",
                            data=("\n".join(lines) + "\n").encode(),
                            method="POST",
                            headers={"Content-Type": "application/x-ndjson"},
                        )
                        urllib.request.urlopen(req, timeout=300).read()
                        lines = []
                if lines:
                    req = urllib.request.Request(
                        f"{base}/_bulk",
                        data=("\n".join(lines) + "\n").encode(),
                        method="POST",
                        headers={"Content-Type": "application/x-ndjson"},
                    )
                    urllib.request.urlopen(req, timeout=300).read()
        result["rows"] = rows
        result["load_seconds"] = round(time.time() - t0, 1)
        t0 = time.time()
        if args.engine == "qdrant":
            while True:
                info = http("GET", f"{base}/collections/logs")["result"]
                if info["status"] == "green" and info.get("indexed_vectors_count", 0) >= rows * 0.99:
                    break
                time.sleep(2)
                if time.time() - t0 > 600:
                    result["index_wait_timeout"] = True
                    break
            result["index_ready_seconds_after_load"] = round(time.time() - t0, 1)
        else:
            http("POST", f"{base}/logs/_refresh", None, 600)
            http("POST", f"{base}/logs/_forcemerge?max_num_segments=1", None, 900)
            result["refresh_merge_seconds"] = round(time.time() - t0, 1)
            stats = http("GET", f"{base}/logs/_stats/store")
            result["store_bytes"] = stats["_all"]["primaries"]["store"]["size_in_bytes"]
        result["mem_after_build"] = container_memory(name)
        cells = []
        if args.engine == "qdrant":

            def ann(q):
                r = http(
                    "POST",
                    f"{base}/collections/logs/points/search",
                    {"vector": q["vec"], "limit": 10, "with_payload": True, "params": {"hnsw_ef": 100}},
                )
                return [x["payload"]["gid"] for x in r["result"]]

            def exact(q):
                r = http(
                    "POST",
                    f"{base}/collections/logs/points/search",
                    {"vector": q["vec"], "limit": 10, "with_payload": True, "params": {"exact": True}},
                )
                return [x["payload"]["gid"] for x in r["result"]]

            s, ex = run(exact, queries, 1, 100, 300, name)
            cells.append({"kind": "qdrant_exact", "conc": 1, **s, "hit_at_10": hit10(ex, queries)})
            for conc in (1, 8, 32):
                s, res = run(ann, queries, conc, args.queries, args.wall_cap, name)
                cell = {
                    "kind": "qdrant_hnsw_ef100",
                    "conc": conc,
                    "load_avg": load_average(),
                    **s,
                    "hit_at_10": hit10(res, queries),
                }
                if conc == 1:
                    overlap = [len(set(res[k]) & set(ex[k])) / 10 for k in ex if k in res]
                    cell["gid_overlap_vs_exact"] = round(sum(overlap) / len(overlap), 4) if overlap else None
                cells.append(cell)
                print(cell, flush=True)
        else:

            def bm25(q):
                r = http(
                    "POST",
                    f"{base}/logs/_search",
                    {
                        "size": 10,
                        "_source": ["gid"],
                        "query": {"match": {"content": {"query": q["text"], "operator": "or"}}},
                    },
                )
                return [x["_source"]["gid"] for x in r["hits"]["hits"]]

            for conc in (1, 8, 32):
                s, res = run(bm25, queries, conc, args.queries, args.wall_cap, name)
                cells.append(
                    {
                        "kind": "opensearch_bm25",
                        "conc": conc,
                        "load_avg": load_average(),
                        **s,
                        "hit_at_10": hit10(res, queries),
                    }
                )
                print(cells[-1], flush=True)
        result["cells"] = cells
        result["mem_after_query"] = container_memory(name)
        (args.out / f"{args.engine}-{args.scale}.json").write_text(json.dumps(result, indent=1))
        print(json.dumps({k: v for k, v in result.items() if k != "cells"}))
    finally:
        if not args.keep:
            subprocess.run(["docker", "stop", name], capture_output=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
