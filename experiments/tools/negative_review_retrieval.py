"""EXP-0109 측정 1: 같은 Incident 문서·같은 정답 정의에서 검색 엔진 비교.

엔진: PostgreSQL 전문 검색(현재 matcher와 같은 SQL), pg_trgm, pgvector(OpenAI 임베딩), Qdrant(같은 임베딩),
OpenSearch BM25, 융합(RRF k=60) 2종. 평가기 측 도구(실험 계층): `evaluation/ground-truth` 정답을 읽는다 (R4는 intelligence/ 한정).

정답·후보 정의는 EXP-0023과 같다: 질의 Incident보다 먼저 종료된 다른 실행의 Incident 중 정답 `scenario_id`가 같은 것.
일회용 컨테이너(nrv-pg 15439, nrv-os 19200, nrv-qd 16333)가 먼저 떠 있어야 한다. 재현 명령은 docs/experiments/0109-*.md.

사용:
  uv run --project intelligence python experiments/tools/negative_review_retrieval.py --out docs/evidence/2026-12-12/negative-review/retrieval
"""

# ruff: noqa: B023  (람다는 같은 반복 안에서 즉시 호출)
import argparse
import gzip
import json
import statistics
import time
import urllib.request
from datetime import datetime
from pathlib import Path

import psycopg

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "experiments" / "runs" / "retrieval-recall" / "es_docs.json"
CACHE = ROOT / "experiments" / "runs" / "negative-review"
PG_DSN = "postgresql://postgres:nrv@127.0.0.1:15439/postgres"
OS_URL = "http://127.0.0.1:19200"
QD_URL = "http://127.0.0.1:16333"
EMBED_MODEL = "text-embedding-3-small"
TOP = 50
RRF_K = 60


def http(method: str, url: str, body=None, headers=None, timeout=60):
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(
        url, data=data, method=method, headers={"Content-Type": "application/json", **(headers or {})}
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        raw = response.read()
        return json.loads(raw) if raw else {}


def env_file_value(name: str) -> str:
    for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
        if line.startswith(name + "="):
            return line.split("=", 1)[1].strip()
    raise SystemExit(f"{name} 없음")


def embed(texts: list[str]) -> list[list[float]]:
    key = env_file_value("LLM_PROVIDER_OPENAI_API_KEY")
    base = env_file_value("LLM_PROVIDER_OPENAI_BASE_URL").rstrip("/")
    out: list[list[float]] = []
    for start in range(0, len(texts), 256):
        batch = [t if t.strip() else " " for t in texts[start : start + 256]]
        payload = http(
            "POST",
            f"{base}/embeddings",
            {"model": EMBED_MODEL, "input": batch},
            {"Authorization": f"Bearer {key}"},
        )
        out.extend(item["embedding"] for item in payload["data"])
    return out


def cached_embeddings(name: str, texts: list[str]) -> list[list[float]]:
    CACHE.mkdir(parents=True, exist_ok=True)
    path = CACHE / f"emb-{name}.json"
    if path.exists():
        cached = json.loads(path.read_text())
        if len(cached) == len(texts):
            return cached
    vectors = embed(texts)
    path.write_text(json.dumps(vectors))
    return vectors


def load_labels() -> dict[str, str]:
    labels = {}
    for path in (ROOT / "evaluation" / "ground-truth").glob("*.json"):
        try:
            content = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            continue
        if content.get("run_id") and content.get("scenario_id"):
            labels[content["run_id"]] = content["scenario_id"]
    return labels


def to_epoch(value: str) -> float:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()


def vec_literal(vector: list[float]) -> str:
    return "[" + ",".join(f"{x:.7g}" for x in vector) + "]"


TERMS_QUERY = (
    "(SELECT to_tsquery('simple', string_agg('''' || replace(replace(lexeme, '\\', '\\\\'), '''', '''''') || '''', ' | '))"
    " FROM unnest(tsvector_to_array(to_tsvector('simple', %(document)s))) AS lexeme)"
)


class Engines:
    def __init__(self, docs, doc_vectors):
        self.docs = docs
        self.pg = psycopg.connect(PG_DSN, autocommit=True)
        self.pg.execute("CREATE EXTENSION IF NOT EXISTS vector")
        self.pg.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
        self.pg.execute("DROP TABLE IF EXISTS d")
        self.pg.execute(
            "CREATE TABLE d (id int primary key, run_id text, resolved_at timestamptz, document text,"
            " vec tsvector, q tsquery, emb vector(1536))"
        )
        for doc, emb in zip(docs, doc_vectors, strict=False):
            self.pg.execute(
                "INSERT INTO d (id, run_id, resolved_at, document, vec, q, emb) VALUES"
                f" (%(id)s, %(run)s, %(ts)s, %(document)s, to_tsvector('simple', %(document)s), {TERMS_QUERY}, %(emb)s::vector)",
                {
                    "id": doc["idx"],
                    "run": doc["run_id"],
                    "ts": doc["resolved_at"],
                    "document": doc["document"],
                    "emb": vec_literal(emb),
                },
            )
        self.pg.execute("CREATE INDEX d_vec ON d USING gin (vec)")
        self.pg.execute("CREATE INDEX d_trgm ON d USING gin (document gin_trgm_ops)")
        self.pg.execute("CREATE INDEX d_hnsw ON d USING hnsw (emb vector_cosine_ops)")
        # Qdrant
        try:
            http("DELETE", f"{QD_URL}/collections/nrv")
        except Exception:
            pass
        http("PUT", f"{QD_URL}/collections/nrv", {"vectors": {"size": 1536, "distance": "Cosine"}})
        points = [
            {
                "id": doc["idx"],
                "vector": emb,
                "payload": {"run_id": doc["run_id"], "ts": to_epoch(doc["resolved_at"])},
            }
            for doc, emb in zip(docs, doc_vectors, strict=False)
        ]
        for start in range(0, len(points), 100):
            http("PUT", f"{QD_URL}/collections/nrv/points?wait=true", {"points": points[start : start + 100]})
        # OpenSearch
        try:
            http("DELETE", f"{OS_URL}/nrv")
        except Exception:
            pass
        http(
            "PUT",
            f"{OS_URL}/nrv",
            {
                "settings": {"index": {"number_of_shards": 1, "number_of_replicas": 0}},
                "mappings": {
                    "properties": {
                        "document": {"type": "text"},
                        "run_id": {"type": "keyword"},
                        "resolved_at": {"type": "date"},
                    }
                },
            },
        )
        bulk = "".join(
            json.dumps({"index": {"_index": "nrv", "_id": d["idx"]}})
            + "\n"
            + json.dumps({"document": d["document"], "run_id": d["run_id"], "resolved_at": d["resolved_at"]})
            + "\n"
            for d in docs
        )
        request = urllib.request.Request(
            f"{OS_URL}/_bulk?refresh=true",
            data=bulk.encode(),
            method="POST",
            headers={"Content-Type": "application/x-ndjson"},
        )
        urllib.request.urlopen(request, timeout=60).read()

    def fts(self, text, doc):
        row = self.pg.execute(
            f"""WITH current AS (SELECT to_tsvector('simple', %(document)s) AS vector, {TERMS_QUERY} AS query)
            SELECT d.id FROM d CROSS JOIN current
            WHERE d.vec @@ current.query AND d.resolved_at < %(before)s AND d.run_id <> %(run)s
            ORDER BY sqrt(ts_rank_cd(d.vec, current.query, 2) * ts_rank_cd(current.vector, d.q, 2)) DESC, d.resolved_at DESC, d.id
            LIMIT {TOP}""",
            {"document": text, "before": doc["resolved_at"], "run": doc["run_id"]},
        ).fetchall()
        return [r[0] for r in row]

    def trgm(self, text, doc):
        rows = self.pg.execute(
            f"""SELECT id FROM d WHERE resolved_at < %(before)s AND run_id <> %(run)s
            ORDER BY similarity(document, %(document)s) DESC, id LIMIT {TOP}""",
            {"document": text, "before": doc["resolved_at"], "run": doc["run_id"]},
        ).fetchall()
        return [r[0] for r in rows]

    def pgvector(self, vector, doc, mode="exact"):
        # exact: 인덱스 스캔 끔(순차 거리 계산). hnsw: 기본 ef_search 40. hnsw_iter: ef_search 200 + 반복 스캔(pgvector 0.8+)
        settings = {
            "exact": ["SET enable_indexscan = off", "SET enable_bitmapscan = off"],
            "hnsw": ["SET enable_indexscan = on", "SET hnsw.ef_search = 40"],
            "hnsw_iter": [
                "SET enable_indexscan = on",
                "SET hnsw.ef_search = 200",
                "SET hnsw.iterative_scan = relaxed_order",
            ],
        }[mode]
        for statement in settings:
            self.pg.execute(statement)
        rows = self.pg.execute(
            f"""SELECT id FROM d WHERE resolved_at < %(before)s AND run_id <> %(run)s
            ORDER BY emb <=> %(v)s::vector, resolved_at DESC, id LIMIT {TOP}""",
            {"v": vec_literal(vector), "before": doc["resolved_at"], "run": doc["run_id"]},
        ).fetchall()
        for statement in (
            "RESET enable_indexscan",
            "RESET enable_bitmapscan",
            "RESET hnsw.ef_search",
            "RESET hnsw.iterative_scan",
        ):
            self.pg.execute(statement)
        return [r[0] for r in rows]

    def qdrant(self, vector, doc):
        body = {
            "vector": vector,
            "limit": TOP,
            "filter": {
                "must": [{"key": "ts", "range": {"lt": to_epoch(doc["resolved_at"])}}],
                "must_not": [{"key": "run_id", "match": {"value": doc["run_id"]}}],
            },
        }
        payload = http("POST", f"{QD_URL}/collections/nrv/points/search", body)
        return [hit["id"] for hit in payload["result"]]

    def opensearch(self, text, doc):
        body = {
            "size": TOP,
            "query": {
                "bool": {
                    "must": {"match": {"document": {"query": text}}},
                    "filter": {"range": {"resolved_at": {"lt": doc["resolved_at"]}}},
                    "must_not": {"term": {"run_id": doc["run_id"]}},
                }
            },
            "_source": False,
        }
        payload = http("POST", f"{OS_URL}/nrv/_search", body)
        return [int(hit["_id"]) for hit in payload["hits"]["hits"]]


def rrf(*rankings, top=TOP):
    scores: dict[int, float] = {}
    for ranking in rankings:
        for rank, key in enumerate(ranking[:TOP], start=1):
            scores[key] = scores.get(key, 0.0) + 1.0 / (RRF_K + rank)
    return sorted(scores, key=lambda key: -scores[key])[:top]


def percentile(values, q):
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, max(0, -(-len(ordered) * q // 100) - 1))]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)

    labels = load_labels()
    docs = json.loads(DOCS.read_text())
    for idx, doc in enumerate(docs):
        doc["idx"] = idx
    doc_vectors = cached_embeddings("docs", [d["document"] for d in docs])
    engines = Engines(docs, doc_vectors)

    summary: dict = {"embedding_model": EMBED_MODEL, "documents": len(docs), "modes": {}}
    per_query_out: dict = {}
    for mode in ("document", "short"):
        if mode == "document":
            queries = [(d, d["document"], doc_vectors[d["idx"]]) for d in docs if d["document"].strip()]
        else:
            short_docs = [d for d in docs if d["document"].strip() and d["document"].splitlines()[0].strip()]
            texts = [d["document"].splitlines()[0][:200] for d in short_docs]
            vectors = cached_embeddings("short", texts)
            queries = [(d, t, v) for d, t, v in zip(short_docs, texts, vectors, strict=False)]
        names = [
            "fts_current",
            "pg_trgm",
            "pgvector_exact",
            "pgvector_hnsw",
            "pgvector_hnsw_iter",
            "qdrant",
            "opensearch_bm25",
            "rrf_fts_pgvector",
            "rrf_bm25_qdrant",
            "rrf_fts_bm25_vec",
        ]
        results = {n: [] for n in names}
        latencies = {
            n: []
            for n in (
                "fts_current",
                "pg_trgm",
                "pgvector_exact",
                "pgvector_hnsw",
                "pgvector_hnsw_iter",
                "qdrant",
                "opensearch_bm25",
            )
        }
        has_candidate = []
        for doc, text, vector in queries:
            expected = labels.get(doc["run_id"])
            if not expected:
                continue
            candidates = [
                o
                for o in docs
                if o["document"].strip()
                and o["run_id"] != doc["run_id"]
                and to_epoch(o["resolved_at"]) < to_epoch(doc["resolved_at"])
                and labels.get(o["run_id"]) == expected
            ]
            has_candidate.append(bool(candidates))
            ranked: dict[str, list[int]] = {}
            for name, call in (
                ("fts_current", lambda: engines.fts(text, doc)),
                ("pg_trgm", lambda: engines.trgm(text, doc)),
                ("pgvector_exact", lambda: engines.pgvector(vector, doc, "exact")),
                ("pgvector_hnsw", lambda: engines.pgvector(vector, doc, "hnsw")),
                ("pgvector_hnsw_iter", lambda: engines.pgvector(vector, doc, "hnsw_iter")),
                ("qdrant", lambda: engines.qdrant(vector, doc)),
                ("opensearch_bm25", lambda: engines.opensearch(text, doc)),
            ):
                started = time.perf_counter()
                ranked[name] = call()
                latencies[name].append((time.perf_counter() - started) * 1000)
            ranked["rrf_fts_pgvector"] = rrf(ranked["fts_current"], ranked["pgvector_exact"])
            ranked["rrf_bm25_qdrant"] = rrf(ranked["opensearch_bm25"], ranked["qdrant"])
            ranked["rrf_fts_bm25_vec"] = rrf(
                ranked["fts_current"], ranked["opensearch_bm25"], ranked["pgvector_exact"]
            )
            for name in names:
                scen = [labels.get(docs[i]["run_id"]) for i in ranked[name]]
                first = next((r for r, s in enumerate(scen, start=1) if s == expected), None)
                results[name].append({"first_rank": first, "top10": scen[:10], "expected": expected})
        mode_summary = {
            "queries": len(has_candidate),
            "queries_with_candidate": sum(has_candidate),
            "engines": {},
        }
        for name in names:
            rows = results[name]
            n = len(rows)

            def recall(k, subset=None):
                selected = [r for r, h in zip(rows, has_candidate, strict=False) if (h or subset is None)]
                return sum(1 for r in selected if r["first_rank"] is not None and r["first_rank"] <= k) / len(
                    selected
                )

            mrr = sum(1 / r["first_rank"] for r in rows if r["first_rank"]) / n
            entry = {
                "recall@1": round(recall(1), 3),
                "recall@10": round(recall(10), 3),
                "recall@50": round(recall(50), 3),
                "recall@10_candidate_only": round(recall(10, subset=True), 3),
                "mrr": round(mrr, 3),
            }
            if name in latencies:
                entry["latency_ms_p50"] = round(statistics.median(latencies[name]), 2)
                entry["latency_ms_p95"] = round(percentile(latencies[name], 95), 2)
            mode_summary["engines"][name] = entry
        summary["modes"][mode] = mode_summary
        per_query_out[mode] = {n: [(r["first_rank"]) for r in results[n]] for n in names}
        print(mode, json.dumps(mode_summary, ensure_ascii=False))

    (args.out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n")
    with gzip.open(args.out / "first-rank-per-query.json.gz", "wt") as handle:
        json.dump(per_query_out, handle)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
