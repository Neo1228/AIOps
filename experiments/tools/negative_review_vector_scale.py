"""EXP-0109 측정 7: pgvector HNSW의 규모 한계(Milvus 도입 상향 조건 "수십만 문서 지연·메모리 한계").

일회용 컨테이너(nrv-pgv, 메모리 768m)에서 768차원 난수 벡터 N건(무작위 구조 없음 = HNSW에 불리한 하한 추정)을 적재해
색인 생성 시간·크기, 질의 지연(p50/p95), 정확 검색 대비 Recall@10을 측정한다. 구조 있는 실제 임베딩과 값이 다를 수 있다.
EXP-0030(10,000건)을 100,000건 이상으로 확장.

사용: uv run --project intelligence python experiments/tools/negative_review_vector_scale.py --out <디렉터리> [--sizes 10000 100000 200000]
"""

import argparse
import json
import statistics
import time
from pathlib import Path

import psycopg

DSN = "postgresql://postgres:nrv@127.0.0.1:15441/postgres"
DIM = 768
QUERIES = 100


def percentile(values, q):
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, max(0, -(-len(ordered) * q // 100) - 1))]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--sizes", type=int, nargs="+", default=[10_000, 100_000, 200_000])
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    rows = []
    with psycopg.connect(DSN, autocommit=True) as connection:
        connection.execute("CREATE EXTENSION IF NOT EXISTS vector")
        connection.execute("SET maintenance_work_mem = '320MB'")
        connection.execute("SET max_parallel_maintenance_workers = 2")
        for size in args.sizes:
            connection.execute("DROP TABLE IF EXISTS v")
            connection.execute(f"CREATE TABLE v (id int primary key, e vector({DIM}))")
            t0 = time.perf_counter()
            connection.execute(
                f"INSERT INTO v SELECT g, (SELECT array_agg(random() - 0.5) FROM generate_series(1, {DIM}) WHERE g > 0)::vector({DIM}) FROM generate_series(1, {size}) g"
            )
            insert_s = time.perf_counter() - t0
            t0 = time.perf_counter()
            connection.execute(
                "CREATE INDEX v_hnsw ON v USING hnsw (e vector_cosine_ops) WITH (m = 16, ef_construction = 64)"
            )
            build_s = time.perf_counter() - t0
            index_mb = float(
                connection.execute("SELECT pg_relation_size('v_hnsw') / 1048576.0").fetchone()[0]
            )
            table_mb = float(connection.execute("SELECT pg_relation_size('v') / 1048576.0").fetchone()[0])
            queries = [
                r[0]
                for r in connection.execute(
                    f"SELECT e::text FROM v ORDER BY random() LIMIT {QUERIES}"
                ).fetchall()
            ]
            for ef in (40, 100):
                connection.execute(f"SET hnsw.ef_search = {ef}")
                latencies, recalls = [], []
                for q in queries:
                    connection.execute("SET enable_indexscan = on")
                    t0 = time.perf_counter()
                    approx = [
                        r[0]
                        for r in connection.execute(
                            "SELECT id FROM v ORDER BY e <=> %s::vector LIMIT 10", (q,)
                        ).fetchall()
                    ]
                    latencies.append((time.perf_counter() - t0) * 1000)
                    connection.execute("SET enable_indexscan = off")
                    exact = [
                        r[0]
                        for r in connection.execute(
                            "SELECT id FROM v ORDER BY e <=> %s::vector LIMIT 10", (q,)
                        ).fetchall()
                    ]
                    recalls.append(len(set(approx) & set(exact)) / 10)
                row = {
                    "vectors": size,
                    "dim": DIM,
                    "ef_search": ef,
                    "insert_s": round(insert_s, 1),
                    "index_build_s": round(build_s, 1),
                    "index_mb": round(index_mb, 1),
                    "table_mb": round(table_mb, 1),
                    "query_ms_p50": round(statistics.median(latencies), 2),
                    "query_ms_p95": round(percentile(latencies, 95), 2),
                    "recall@10_vs_exact": round(statistics.mean(recalls), 3),
                }
                rows.append(row)
                print(json.dumps(row), flush=True)
    (args.out / "vector-scale.json").write_text(json.dumps(rows, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
