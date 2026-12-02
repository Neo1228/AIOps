"""검색 대규모 확장 시험 (10k Incident): HNSW 근사 회수·지연, 전문 검색 지연 (EXP-0030).

- 코퍼스: `retrieval_eval2`의 실제 Incident 666건을 복제·노이즈로 `retrieval_scale`에 N건 생성.
- 정답 품질이 아니라 **인덱스 근사 손실과 지연**을 측정한다. 질의 = 원본 문서·임베딩.
- HNSW 인덱스를 비운 뒤 적재하고, 생성 시간·크기·정확 검색 대비 Recall@10을 잰다.

  uv run --project intelligence python experiments/tools/retrieval_scale.py --n 10000 --queries 200
"""

import argparse
import json
import math
import random
import statistics
import time
import uuid
from pathlib import Path

import psycopg
from incident_intelligence.correlation.domain.fingerprint import FingerprintMethod
from incident_intelligence.retrieval.adapters.postgres_full_text_incident_matcher import (
    PostgresFullTextIncidentMatcher,
)

ROOT = Path(__file__).resolve().parents[2]
DSN = "postgresql://intelligence:intelligence@localhost:5433/intelligence"
BASE = "retrieval_eval2"
TARGET = "retrieval_scale"
BATCH = 500


def noise_vector(base: list[float], seed: int) -> list[float]:
    rng = random.Random(seed)
    return [value + rng.uniform(-0.002, 0.002) for value in base]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--n", type=int, default=10000)
    parser.add_argument("--queries", type=int, default=200)
    parser.add_argument("--k", type=int, default=10)
    parser.add_argument("--ef-search", type=int, default=40)
    parser.add_argument(
        "--random-embeddings",
        action="store_true",
        help="중복 복제 대신 독립 난수 임베딩(구면 근사)으로 근사 품질 측정",
    )
    parser.add_argument("--fts-queries", type=int, default=None, help="FTS 지연 측정 질의 수(기본 queries)")
    args = parser.parse_args(argv)

    with psycopg.connect(DSN, autocommit=True, options=f"-c search_path={TARGET},public") as connection:
        base_rows = connection.execute(
            "SELECT i.incident_id, i.run_id, i.detected_at, i.resolved_at, d.document, d.document_query::text,"
            " d.embedding::text FROM retrieval_eval2.incident i"
            " JOIN retrieval_eval2.incident_document d USING (incident_id)"
            " WHERE i.method = 'a4' AND i.status = 'RESOLVED' AND d.embedding IS NOT NULL"
            " ORDER BY i.incident_id"
        ).fetchall()
        base = [
            {
                "run_id": row[1],
                "detected_at": row[2],
                "resolved_at": row[3],
                "document": row[4],
                "query": row[5],
                "embedding": [float(value) for value in row[6].strip("[]").split(",")],
            }
            for row in base_rows
        ]
        if args.random_embeddings:
            rng = random.Random(20261202)
            base = [
                {
                    "run_id": f"synthetic-{index}",
                    "detected_at": base_rows[0][2],
                    "resolved_at": base_rows[0][3],
                    "document": f"synthetic document {index} token{index}",
                    "query": "synthetic",
                    "embedding": [rng.gauss(0, 1) for _ in range(768)],
                }
                for index in range(args.queries)
            ]
        connection.execute("TRUNCATE incident_document, incident CASCADE")
        connection.execute("DROP INDEX IF EXISTS incident_document_embedding_hnsw")
        started = time.perf_counter()
        rows = []
        index = 0
        while len(rows) < args.n:
            item = base[index % len(base)]
            cycle = index // len(base)
            embedding = (
                [
                    value + random.Random(index * 7919 + dim).gauss(0, 0.02)
                    for dim, value in enumerate(item["embedding"])
                ]
                if args.random_embeddings
                else noise_vector(item["embedding"], index)
            )
            rows.append(
                (
                    item["run_id"] + f"#{cycle}",
                    item["detected_at"],
                    item["resolved_at"],
                    item["document"] + f"\ninstance {index}",
                    item["query"],
                    embedding,
                )
            )
            index += 1
        incident_rows = []
        document_rows = []
        run_rows = []
        for run_id, detected_at, resolved_at, document, query, embedding in rows:
            incident_id = uuid.uuid4()
            run_rows.append((run_id, detected_at, resolved_at))
            incident_rows.append((incident_id, run_id, detected_at, resolved_at))
            document_rows.append((incident_id, document, query, embedding))
        connection.execute("SET synchronous_commit = off")
        for start in range(0, len(rows), BATCH):
            connection.cursor().executemany(
                "INSERT INTO observation_run (run_id, started_at, ended_at) VALUES (%s, %s, %s)"
                " ON CONFLICT (run_id) DO NOTHING",
                run_rows[start : start + BATCH],
            )
            connection.cursor().executemany(
                "INSERT INTO incident (incident_id, method, fingerprint, run_id, status, detected_at, resolved_at)"
                " VALUES (%s, 'a4', 'synthetic', %s, 'RESOLVED', %s, %s)",
                incident_rows[start : start + BATCH],
            )
            connection.cursor().executemany(
                "INSERT INTO incident_document (incident_id, document, document_query, embedding)"
                " VALUES (%s, %s, %s::tsquery, %s::public.vector)",
                document_rows[start : start + BATCH],
            )
        load_seconds = time.perf_counter() - started
        build_started = time.perf_counter()
        connection.execute(
            "CREATE INDEX incident_document_embedding_hnsw ON incident_document"
            " USING hnsw (embedding public.vector_cosine_ops)"
        )
        build_seconds = time.perf_counter() - build_started
        index_size = connection.execute(
            "SELECT pg_relation_size('incident_document_embedding_hnsw')"
        ).fetchone()[0]
        count = connection.execute("SELECT count(*) FROM incident").fetchone()[0]

        query_rows = base[: args.queries]
        matcher = PostgresFullTextIncidentMatcher(connection)
        vector_times, exact_times, fts_times, overlaps = [], [], [], []
        for item in query_rows:
            vector = item["embedding"]
            started = time.perf_counter()
            with connection.transaction():
                connection.execute("SET LOCAL enable_indexscan = off")
                connection.execute("SET LOCAL enable_bitmapscan = off")
                exact = [
                    row[0]
                    for row in connection.execute(
                        "SELECT incident_id FROM incident_document"
                        " ORDER BY embedding OPERATOR(public.<=>) %s::public.vector LIMIT %s",
                        (vector, args.k),
                    ).fetchall()
                ]
            exact_times.append(time.perf_counter() - started)
            started = time.perf_counter()
            connection.execute(f"SET hnsw.ef_search = {int(args.ef_search)}")
            approx = [
                row[0]
                for row in connection.execute(
                    "SELECT incident_id FROM incident_document"
                    " ORDER BY embedding OPERATOR(public.<=>) %s::public.vector LIMIT %s",
                    (vector, args.k),
                ).fetchall()
            ]
            vector_times.append(time.perf_counter() - started)
            overlaps.append(len(set(exact) & set(approx)) / args.k)
            if args.fts_queries is None or len(fts_times) < args.fts_queries:
                started = time.perf_counter()
                matcher.find_similar(FingerprintMethod.A4, item["document"], limit=args.k)
                fts_times.append(time.perf_counter() - started)

    def percentile(values: list[float], fraction: float) -> float:
        ordered = sorted(values)
        return ordered[min(len(ordered) - 1, max(0, math.ceil(len(ordered) * fraction) - 1))]

    summary = {
        "documents": count,
        "load_seconds": round(load_seconds, 1),
        "index_build_seconds": round(build_seconds, 1),
        "index_size_mb": round(index_size / 1024 / 1024, 1),
        "queries": len(query_rows),
        "hnsw_ef_search": args.ef_search,
        "hnsw_recall_at_k": round(statistics.fmean(overlaps), 4),
        "hnsw_latency_ms_p50": round(percentile(vector_times, 0.5) * 1000, 2),
        "hnsw_latency_ms_p95": round(percentile(vector_times, 0.95) * 1000, 2),
        "exact_latency_ms_p50": round(percentile(exact_times, 0.5) * 1000, 2),
        "exact_latency_ms_p95": round(percentile(exact_times, 0.95) * 1000, 2),
        "fts_latency_ms_p50": round(percentile(fts_times, 0.5) * 1000, 2),
        "fts_latency_ms_p95": round(percentile(fts_times, 0.95) * 1000, 2),
    }
    mode = "random" if args.random_embeddings else "clone"
    out = ROOT / "experiments" / "runs" / "retrieval-recall" / f"scale_{count}_{mode}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
