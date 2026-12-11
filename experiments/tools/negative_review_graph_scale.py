"""EXP-0109 측정 6: 관계 탐색 하위 단계(애플리케이션 BFS, 재귀 CTE)의 규모별 한계.

Neo4j 도입 상향 조건(tech-adoption.md 관계 탐색 L0→L1→L2): 노드·간선 수, 탐색 깊이별 질의 지연 p95.
합성 방향 그래프(노드당 평균 나가는 간선 3, 무작위, 시드 고정)에서 "시작 노드의 하위 의존 전체(깊이 ≤ D)" 질의를
(a) 메모리 BFS(적재 후), (b) PostgreSQL 재귀 CTE(src 인덱스)로 시작 노드 100개 무작위 측정한다. Neo4j 자체는 미측정.
일회용 PostgreSQL(nrv-pg)의 `graph` DB만 사용한다.

사용: uv run --project intelligence python experiments/tools/negative_review_graph_scale.py --out <디렉터리>
"""

import argparse
import json
import random
import statistics
import time
from collections import deque
from pathlib import Path

import psycopg

ADMIN = "postgresql://postgres:nrv@127.0.0.1:15439/postgres"
GRAPH = "postgresql://postgres:nrv@127.0.0.1:15439/graph"
DEGREE = 3
QUERIES = 100


def percentile(values, q):
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, max(0, -(-len(ordered) * q // 100) - 1))]


def bfs(adjacency, start, depth):
    seen = {start}
    frontier = deque([(start, 0)])
    while frontier:
        node, d = frontier.popleft()
        if d == depth:
            continue
        for nxt in adjacency.get(node, ()):
            if nxt not in seen:
                seen.add(nxt)
                frontier.append((nxt, d + 1))
    return len(seen) - 1


CTE = """
WITH RECURSIVE walk(node, depth) AS (
    SELECT %(start)s::int, 0
  UNION
    SELECT e.dst, w.depth + 1 FROM walk w JOIN edge e ON e.src = w.node WHERE w.depth < %(depth)s
)
SELECT count(DISTINCT node) - 1 FROM walk
"""


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    with psycopg.connect(ADMIN, autocommit=True) as admin:
        admin.execute("DROP DATABASE IF EXISTS graph")
        admin.execute("CREATE DATABASE graph")
    rows = []
    with psycopg.connect(GRAPH, autocommit=True) as connection:
        for nodes in (57, 1_000, 10_000, 100_000, 300_000):
            rng = random.Random(42)
            edges = [(src, rng.randrange(nodes)) for src in range(nodes) for _ in range(DEGREE)]
            connection.execute("DROP TABLE IF EXISTS edge")
            connection.execute("CREATE TABLE edge (src int, dst int)")
            with connection.cursor() as cursor, cursor.copy("COPY edge (src, dst) FROM STDIN") as copy:
                for src, dst in edges:
                    copy.write_row((src, dst))
            connection.execute("CREATE INDEX edge_src ON edge (src)")
            connection.execute("ANALYZE edge")
            load_started = time.perf_counter()
            adjacency: dict[int, list[int]] = {}
            for src, dst in connection.execute("SELECT src, dst FROM edge"):
                adjacency.setdefault(src, []).append(dst)
            load_ms = (time.perf_counter() - load_started) * 1000
            starts = [rng.randrange(nodes) for _ in range(QUERIES)]
            for depth in (2, 4, 6):
                bfs_ms, cte_ms, reach, agree = [], [], [], True
                for start in starts:
                    t0 = time.perf_counter()
                    expected = bfs(adjacency, start, depth)
                    bfs_ms.append((time.perf_counter() - t0) * 1000)
                    t0 = time.perf_counter()
                    got = connection.execute(CTE, {"start": start, "depth": depth}).fetchone()[0]
                    cte_ms.append((time.perf_counter() - t0) * 1000)
                    reach.append(expected)
                    agree = agree and expected == got
                row = {
                    "nodes": nodes,
                    "edges": len(edges),
                    "depth": depth,
                    "reached_median": int(statistics.median(reach)),
                    "reached_p95": percentile(reach, 95),
                    "bfs_ms_p50": round(statistics.median(bfs_ms), 3),
                    "bfs_ms_p95": round(percentile(bfs_ms, 95), 3),
                    "cte_ms_p50": round(statistics.median(cte_ms), 2),
                    "cte_ms_p95": round(percentile(cte_ms, 95), 2),
                    "results_agree": agree,
                    "bfs_load_ms": round(load_ms, 1),
                }
                rows.append(row)
                print(json.dumps(row))
    (args.out / "graph-scale.json").write_text(json.dumps(rows, indent=2) + "\n")
    with psycopg.connect(ADMIN, autocommit=True) as admin:
        admin.execute("DROP DATABASE IF EXISTS graph")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
