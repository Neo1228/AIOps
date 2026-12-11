"""EXP-0112 측정 2: 일회용 pgvector/pg17 컨테이너(메모리 1 GiB)에서 FTS·pg_trgm·HNSW·IVFFlat 규모 측정.

하위 명령:
  up     컨테이너 기동(`nrv-scalelogs-pg`, 포트 15470, 메모리 1g, CPU 4)
  load   코퍼스 전체를 `master` 표로 적재(임베딩 포함)
  scale  `docs_<scale>` 표 생성 + 색인 생성 시간·크기 측정 + 질의 측정(1·8·32 동시, 품질)
  down   컨테이너 제거

임베딩은 로컬 해시 TF-IDF(`scale_logs_common.Embedder`), 외부 API 호출 0건.

사용 예:
  uv run --project intelligence --with numpy python experiments/tools/scale_logs_pg.py up
  uv run --project intelligence --with numpy python experiments/tools/scale_logs_pg.py load
  uv run --project intelligence --with numpy python experiments/tools/scale_logs_pg.py scale 1m --out docs/evidence/2026-12-12/scale-logs/pg
"""

import argparse
import json
import queue
import subprocess
import threading
import time
from pathlib import Path

import psycopg
from scale_logs_common import (
    DERIVED,
    SCALE_TIER,
    build_idf,
    container_memory,
    corpus_rows,
    load_average,
    load_embedder,
    summarize,
    unescape,
)

NAME = "nrv-scalelogs-pg"
PORT = 15470
DSN = f"postgresql://postgres:nrv@127.0.0.1:{PORT}/postgres"
IMAGE = "pgvector/pgvector:pg17"
PG_FLAGS = [
    "shared_buffers=192MB",
    "effective_cache_size=768MB",
    "work_mem=8MB",
    "maintenance_work_mem=512MB",
    "max_parallel_maintenance_workers=3",
    "max_wal_size=8GB",
    "checkpoint_timeout=15min",
    "jit=off",
    "max_connections=100",
    "shared_preload_libraries=pg_stat_statements",
]


def sh(cmd: list[str], **kw) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, **kw)


def cmd_up(_args) -> None:
    flags = [x for f in PG_FLAGS for x in ("-c", f)]
    out = sh(
        [
            "docker", "run", "-d", "--rm", "--name", NAME, "-m", "1g", "--memory-swap", "1g", "--cpus", "4",
            "--shm-size", "256m", "-e", "POSTGRES_PASSWORD=nrv", "-p", f"127.0.0.1:{PORT}:5432",
            IMAGE, *flags,
        ]
    )  # fmt: skip
    print(out.stdout.strip(), out.stderr.strip())
    for _ in range(60):
        try:
            with psycopg.connect(DSN, connect_timeout=2):
                break
        except psycopg.OperationalError:
            time.sleep(1)
    with psycopg.connect(DSN, autocommit=True) as c:
        c.execute("CREATE EXTENSION IF NOT EXISTS vector")
        c.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
        c.execute("CREATE EXTENSION IF NOT EXISTS pg_stat_statements")
        print(
            c.execute("SELECT version()").fetchone()[0],
            c.execute("SELECT extversion FROM pg_extension WHERE extname='vector'").fetchone(),
        )


def cmd_down(_args) -> None:
    print(sh(["docker", "stop", NAME]).stdout.strip())


def cmd_load(args) -> None:
    idf_path = DERIVED / "idf.json"
    corpus = DERIVED / "corpus.tsv"
    if not idf_path.exists():
        t0 = time.time()
        idf_path.write_text(json.dumps(build_idf(corpus)))
        print("idf built", round(time.time() - t0, 1), "s")
    embedder = load_embedder()
    with psycopg.connect(DSN, autocommit=True) as conn:
        conn.execute("DROP TABLE IF EXISTS master")
        conn.execute(
            "CREATE TABLE master (id bigint, tier smallint, dataset smallint, gid int, tenant smallint, content text, emb vector(128))"
        )
        t0 = time.time()
        n = 0
        with conn.cursor() as cur, cur.copy("COPY master FROM STDIN") as copy:
            for _line, id_, tier, dataset, gid, tenant, text in corpus_rows(corpus, 99):
                lit = embedder.literal(unescape(text))
                copy.write(f"{id_}\t{tier}\t{dataset}\t{gid}\t{tenant}\t{text}\t{lit}\n".encode())
                n += 1
                if args.limit and n >= args.limit:
                    break
                if n % 500_000 == 0:
                    print(n, round(time.time() - t0, 1), "s", flush=True)
        load_s = time.time() - t0
        size = conn.execute("SELECT pg_total_relation_size('master')").fetchone()[0]
        print(
            json.dumps(
                {
                    "rows": n,
                    "load_seconds": round(load_s, 1),
                    "rows_per_s": round(n / load_s),
                    "master_bytes": size,
                }
            )
        )


# ---------------------------------------------------------------- 질의 정의


def tsquery_text(lexemes: list[str]) -> str:
    return " | ".join("'" + x.replace("\\", "\\\\").replace("'", "''") + "'" for x in lexemes)


def load_queries(embedder) -> list[dict]:
    queries = [json.loads(line) for line in open(DERIVED / "queries.jsonl", encoding="utf-8")]
    with psycopg.connect(DSN, autocommit=True) as conn:
        for q in queries:
            q["lexemes"] = conn.execute(
                "SELECT tsvector_to_array(to_tsvector('simple', %s))", (q["text"],)
            ).fetchone()[0]
            q["vec"] = embedder.literal(q["text"])
    return queries


def load_df(conn, table: str) -> dict[str, int]:
    return {
        w: n for w, n in conn.execute(f"SELECT word, ndoc FROM ts_stat('SELECT tsv FROM {table}')").fetchall()
    }


def make_sql(kind: str, table: str, cfg: dict):
    """(sql, 인자 구성 함수, 세션 설정 목록)."""
    if kind == "fts_or_full":
        sql = (
            f"SELECT id, gid, ts_rank_cd(tsv, q, 2) AS s FROM {table}, to_tsquery('simple', %s) q "
            "WHERE tsv @@ q ORDER BY s DESC, id LIMIT 10"
        )
        return sql, lambda q: (tsquery_text(q["lexemes"]),), []
    if kind == "fts_or_pruned8":
        sql = (
            f"SELECT id, gid, ts_rank_cd(tsv, q, 2) AS s FROM {table}, to_tsquery('simple', %s) q "
            "WHERE tsv @@ q ORDER BY s DESC, id LIMIT 10"
        )
        df = cfg["df"]

        def args(q):
            cand = (
                sorted((x for x in q["lexemes"] if df.get(x, 0) >= 2), key=lambda x: df[x])[:8]
                or q["lexemes"][:8]
            )
            return (tsquery_text(cand),)

        return sql, args, []
    if kind == "trgm":
        sql = f"SELECT id, gid, similarity(content, %s) AS s FROM {table} WHERE content %% %s ORDER BY s DESC, id LIMIT 10"
        return sql, lambda q: (q["text"], q["text"]), ["SET pg_trgm.similarity_threshold = 0.4"]
    if kind.startswith("hnsw") or kind.startswith("ivf") or kind == "vec_exact":
        sql = f"SELECT id, gid, emb <=> %s::vector AS d FROM {table} ORDER BY emb <=> %s::vector LIMIT 10"
        sets = {
            "vec_exact": [
                "SET enable_indexscan=off",
                "SET enable_bitmapscan=off",
                "SET max_parallel_workers_per_gather=4",
            ],
        }.get(kind, [])
        if kind.startswith("hnsw"):
            sets = [f"SET hnsw.ef_search = {cfg['ef']}"]
        if kind.startswith("ivf"):
            sets = [f"SET ivfflat.probes = {cfg['probes']}"]
        return sql, lambda q: (q["vec"], q["vec"]), sets
    raise ValueError(kind)


def run_pass(kind, table, queries, cfg, conc, max_n, wall_cap, mem_name=NAME, keep_results=False):
    sql, argfn, sets = make_sql(kind, table, cfg)
    work: queue.Queue = queue.Queue()
    for q in queries[:max_n]:
        work.put(q)
    lat: list[float] = []
    results: dict[int, list] = {}
    errors = [0]
    lock = threading.Lock()
    stop_at = time.time() + wall_cap
    mem_samples: list[dict] = []
    stop_mem = threading.Event()

    def sampler():
        while not stop_mem.is_set():
            m = container_memory(mem_name)
            if m:
                mem_samples.append(m)
            stop_mem.wait(4)

    def worker():
        conn = psycopg.connect(DSN, autocommit=True)
        conn.execute("SET statement_timeout = 20000")
        for s in sets:
            conn.execute(s)
        while time.time() < stop_at:
            try:
                q = work.get_nowait()
            except queue.Empty:
                break
            t0 = time.perf_counter()
            try:
                rows = conn.execute(sql, argfn(q)).fetchall()
                dt = (time.perf_counter() - t0) * 1000
                with lock:
                    lat.append(dt)
                    if keep_results:
                        results[q["line"]] = [(r[0], r[1], float(r[2])) for r in rows]
            except psycopg.Error:
                with lock:
                    errors[0] += 1
                    lat.append((time.perf_counter() - t0) * 1000)
        conn.close()

    ms = threading.Thread(target=sampler, daemon=True)
    ms.start()
    t0 = time.time()
    threads = [threading.Thread(target=worker) for _ in range(conc)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    wall = time.time() - t0
    stop_mem.set()
    out = summarize(lat, errors[0], wall)
    if mem_samples:
        out["mem_current_max_mib"] = max(m["current_mib"] for m in mem_samples)
        out["mem_anon_max_mib"] = max(m["anon_mib"] for m in mem_samples)
    return out, results


def quality(results: dict, queries: list[dict], scale: str) -> dict:
    by_line = {q["line"]: q for q in queries}
    hits = precision = n = 0
    for line, rows in results.items():
        gid = by_line[line]["gid"]
        rel = [1 if r[1] == gid else 0 for r in rows]
        n += 1
        hits += 1 if any(rel) else 0
        precision += sum(rel) / 10
    return {
        "queries_scored": n,
        "hit_at_10": round(hits / n, 4) if n else None,
        "precision_at_10": round(precision / n, 4) if n else None,
    }


def ann_recall(ann: dict, exact: dict) -> float | None:
    got = tot = 0
    for line, ex in exact.items():
        if line not in ann or not ex:
            continue
        thr = ex[-1][2] + 1e-5
        got += sum(1 for r in ann[line] if r[2] <= thr)
        tot += len(ex)
    return round(got / tot, 4) if tot else None


# ---------------------------------------------------------------- 규모 측정


def build_index(conn, name: str, ddl: str, table: str, mem_name=NAME) -> dict:
    stop = threading.Event()
    samples: list[dict] = []

    def sampler():
        while not stop.is_set():
            m = container_memory(mem_name)
            if m:
                samples.append(m)
            stop.wait(5)

    notices: list[str] = []
    conn.add_notice_handler(lambda d: notices.append(d.message_primary))
    th = threading.Thread(target=sampler, daemon=True)
    th.start()
    t0 = time.time()
    status = "ok"
    try:
        conn.execute(ddl)
    except psycopg.Error as exc:
        status = f"error: {exc}"
    secs = time.time() - t0
    stop.set()
    size = None
    if status == "ok":
        size = conn.execute("SELECT pg_relation_size(%s::regclass)", (name,)).fetchone()[0]
    return {
        "index": name,
        "build_seconds": round(secs, 1),
        "size_bytes": size,
        "status": status,
        "notices": notices[:5],
        "mem_peak_mib": max((m["current_mib"] for m in samples), default=None),
        "mem_anon_peak_mib": max((m["anon_mib"] for m in samples), default=None),
        "load_avg": load_average(),
    }


def cmd_scale(args) -> None:
    scale = args.scale
    tier = SCALE_TIER[scale]
    table = f"docs_{scale}"
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    result: dict = {
        "scale": scale,
        "table": table,
        "image": IMAGE,
        "container": {"mem": "1g", "cpus": 4},
        "pg_flags": PG_FLAGS,
    }
    with psycopg.connect(DSN, autocommit=True) as conn:
        conn.execute("SET maintenance_work_mem='512MB'")
        if not args.skip_create:
            t0 = time.time()
            conn.execute(f"DROP TABLE IF EXISTS {table}")
            conn.execute(
                f"CREATE TABLE {table} AS SELECT id, dataset, gid, tenant, content, emb, to_tsvector('simple', content) AS tsv FROM master WHERE tier <= {tier}"
            )
            result["ctas_seconds"] = round(time.time() - t0, 1)
            t0 = time.time()
            conn.execute(f"ALTER TABLE {table} ADD PRIMARY KEY (id)")
            result["pk_seconds"] = round(time.time() - t0, 1)
            conn.execute(f"VACUUM (ANALYZE) {table}")
        result["rows"] = conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
        result["table_bytes"] = conn.execute(f"SELECT pg_relation_size('{table}')").fetchone()[0]
        result["toast_bytes"] = conn.execute(
            f"SELECT pg_total_relation_size('{table}') - pg_relation_size('{table}') - pg_indexes_size('{table}')"
        ).fetchone()[0]
        result["pk_bytes"] = conn.execute(f"SELECT pg_relation_size('{table}_pkey')").fetchone()[0]
        builds = []
        wanted = args.indexes.split(",")
        ddls = {
            "gin_tsv": (f"{table}_tsv", f"CREATE INDEX {table}_tsv ON {table} USING gin (tsv)"),
            "gin_trgm": (
                f"{table}_trgm",
                f"CREATE INDEX {table}_trgm ON {table} USING gin (content gin_trgm_ops)",
            ),
            "hnsw": (
                f"{table}_hnsw",
                f"CREATE INDEX {table}_hnsw ON {table} USING hnsw (emb vector_cosine_ops) WITH (m = 16, ef_construction = 64)",
            ),
            "ivfflat": (
                f"{table}_ivf",
                f"CREATE INDEX {table}_ivf ON {table} USING ivfflat (emb vector_cosine_ops) WITH (lists = {max(100, int(result['rows'] ** 0.5))})",
            ),
        }
        if not args.skip_build:
            for key in wanted:
                if key in ddls:
                    name, ddl = ddls[key]
                    conn.execute(f"DROP INDEX IF EXISTS {name}")
                    conn.execute(f"SET max_parallel_maintenance_workers = {args.maint_workers}")
                    conn.execute("CHECKPOINT")
                    builds.append(build_index(conn, name, ddl, table))
                    print(builds[-1], flush=True)
            conn.execute(f"ANALYZE {table}")
        result["builds"] = builds
        (out_dir / f"{scale}-build{args.result_suffix}.json").write_text(json.dumps(result, indent=1))
        if args.build_only:
            return
        embedder = load_embedder()
        queries = load_queries(embedder)
        cfg = {"df": None}
        df_path = DERIVED / "df_simple.json"
        if df_path.exists():
            cfg["df"] = json.loads(df_path.read_text())
        else:
            if scale == "1m":
                cfg["df"] = load_df(conn, table)
                df_path.write_text(json.dumps(cfg["df"]))
            else:
                raise SystemExit("먼저 1m 규모로 df_simple.json 생성")
        cells = []
        exact_sample = queries[: args.exact_sample]
        exact_res: dict = {}
        if "hnsw" in wanted or "ivfflat" in wanted:
            stat, exact_res = run_pass(
                "vec_exact", table, exact_sample, cfg, 1, args.exact_sample, 3600, keep_results=True
            )
            cells.append({"kind": "vec_exact", "conc": 1, **stat, **quality(exact_res, queries, scale)})
            print(cells[-1], flush=True)
        plan = []
        if "gin_tsv" in wanted:
            plan += [("fts_or_full", {}), ("fts_or_pruned8", cfg)]
        if "gin_trgm" in wanted:
            plan += [("trgm", {})]
        if "hnsw" in wanted:
            plan += [("hnsw_ef40", {"ef": 40}), ("hnsw_ef100", {"ef": 100})]
        if "ivfflat" in wanted:
            plan += [("ivf_p10", {"probes": 10}), ("ivf_p30", {"probes": 30})]
        for kind, kcfg in plan:
            for conc in (1, 8, 32):
                max_n = args.queries if conc == 1 else args.queries_conc
                cfgx = dict(kcfg)
                if kind == "fts_or_pruned8":
                    cfgx = {"df": cfg["df"]}
                stat, res = run_pass(
                    kind, table, queries, cfgx, conc, max_n, args.wall_cap, keep_results=(conc == 1)
                )
                cell = {"kind": kind, "conc": conc, "load_avg": load_average(), **stat}
                if conc == 1:
                    cell.update(quality(res, queries, scale))
                    if kind.startswith(("hnsw", "ivf")):
                        cell["ann_recall_vs_exact"] = ann_recall(res, exact_res)
                        cell["ann_recall_sample"] = len(exact_res)
                cells.append(cell)
                print(cell, flush=True)
        result["cells"] = cells
        result["sizes_after"] = {
            r[0]: r[1]
            for r in conn.execute(
                "SELECT indexrelname, pg_relation_size(indexrelid) FROM pg_stat_user_indexes WHERE relname = %s",
                (table,),
            ).fetchall()
        }
        (out_dir / f"{scale}-query{args.result_suffix}.json").write_text(json.dumps(result, indent=1))


def main() -> int:
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("up").set_defaults(fn=cmd_up)
    sub.add_parser("down").set_defaults(fn=cmd_down)
    pl = sub.add_parser("load")
    pl.add_argument("--limit", type=int, default=0)
    pl.set_defaults(fn=cmd_load)
    ps = sub.add_parser("scale")
    ps.add_argument("scale", choices=list(SCALE_TIER))
    ps.add_argument("--out", required=True)
    ps.add_argument("--indexes", default="gin_tsv,gin_trgm,hnsw,ivfflat")
    ps.add_argument("--skip-create", action="store_true")
    ps.add_argument(
        "--maint-workers", type=int, default=3, help="병렬 색인 작업자(HNSW는 공유 메모리 한도로 0 필요)"
    )
    ps.add_argument("--result-suffix", default="")
    ps.add_argument("--skip-build", action="store_true")
    ps.add_argument("--build-only", action="store_true")
    ps.add_argument("--queries", type=int, default=1000)
    ps.add_argument("--queries-conc", type=int, default=600)
    ps.add_argument("--wall-cap", type=int, default=180)
    ps.add_argument("--exact-sample", type=int, default=200)
    ps.set_defaults(fn=cmd_scale)
    args = p.parse_args()
    args.fn(args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
