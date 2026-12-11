"""그래프 질의 지연 비교: 파이썬 BFS vs 일회용 Neo4j (EXP-0114 도입 검토, ADR-0087 proposed). 컨테이너는 호출자가 띄우고 제거한다.

입력: `scale_rca_graph.py --dump-edges`의 JSON(시스템별 caller→callee 간선, Train Ticket trace에서 복원한 실제 그래프)과
같은 차수 분포의 합성 확대 그래프 (`--synthetic N`: 노드 N, 노드당 평균 나가는 간선 2.1(실제 tt 55/26), 시드 고정).
질의 = "시작 서비스의 하위 호출 전체(도달 가능 집합)". 결과 집합이 두 방식에서 같은지 검증하고, 시작 노드마다 반복 시간을 잰다.

사용: docker run -d --rm --name nrv-scalerca-neo4j -m 1g -e NEO4J_AUTH=none -p 17687:7687 neo4j:5.26-community
      uv run --no-project --with neo4j python experiments/tools/scale_rca_graph_neo4j.py --edges edges.json --out out.json
"""

from __future__ import annotations

import argparse
import json
import random
import statistics
import subprocess
import time
from collections import defaultdict, deque
from pathlib import Path

from neo4j import GraphDatabase

URI = "bolt://127.0.0.1:17687"
REPEATS = 20


def percentile(values: list[float], q: float) -> float:
    ordered = sorted(values)
    index = max(1, -(-int(q * len(ordered)) // 100)) - 1
    return ordered[min(index, len(ordered) - 1)]


def bfs(graph: dict[str, list[str]], start: str) -> set[str]:
    seen = {start}
    queue = deque([start])
    while queue:
        for child in graph.get(queue.popleft(), ()):
            if child not in seen:
                seen.add(child)
                queue.append(child)
    seen.discard(start)
    return seen


def synthetic(nodes: int, degree: float, seed: int = 114) -> list[tuple[str, str]]:
    rng = random.Random(seed)
    edges = set()
    while len(edges) < int(nodes * degree):
        a, b = rng.randrange(nodes), rng.randrange(nodes)
        if a != b:
            edges.add((f"s{a}", f"s{b}"))
    return sorted(edges)


def measure(driver, name: str, edges: list[tuple[str, str]], starts: list[str]) -> dict[str, object]:
    graph: dict[str, list[str]] = defaultdict(list)
    for caller, callee in edges:
        graph[caller].append(callee)
    nodes = sorted({n for e in edges for n in e})
    with driver.session() as session:
        session.run("MATCH (n) DETACH DELETE n").consume()
        session.run("CREATE INDEX svc IF NOT EXISTS FOR (s:Service) ON (s.name)").consume()
        started = time.perf_counter()
        for chunk in range(0, len(nodes), 5000):
            session.run(
                "UNWIND $n AS name CREATE (:Service {name: name})", n=nodes[chunk : chunk + 5000]
            ).consume()
        for chunk in range(0, len(edges), 5000):
            session.run(
                "UNWIND $e AS e MATCH (a:Service {name: e[0]}), (b:Service {name: e[1]}) CREATE (a)-[:CALLS]->(b)",
                e=[list(x) for x in edges[chunk : chunk + 5000]],
            ).consume()
        load_ms = (time.perf_counter() - started) * 1000
        python_ms, neo_ms = [], []
        mismatches = 0
        for start in starts:
            expected = bfs(graph, start)
            for _ in range(REPEATS):
                t = time.perf_counter()
                bfs(graph, start)
                python_ms.append((time.perf_counter() - t) * 1000)
            for _ in range(REPEATS):
                t = time.perf_counter()
                found = {
                    r["name"]
                    for r in session.run(
                        "MATCH (:Service {name: $s})-[:CALLS*1..]->(d:Service) WHERE d.name <> $s RETURN DISTINCT d.name AS name",
                        s=start,
                    )
                }
                neo_ms.append((time.perf_counter() - t) * 1000)
            mismatches += int(found != expected)
    return {
        "graph": name,
        "nodes": len(nodes),
        "edges": len(edges),
        "start_nodes": len(starts),
        "neo4j_load_ms": round(load_ms, 1),
        "result_mismatches": mismatches,
        "python_bfs_ms": {
            "p50": round(statistics.median(python_ms), 4),
            "p95": round(percentile(python_ms, 95), 4),
        },
        "neo4j_var_length_ms": {
            "p50": round(statistics.median(neo_ms), 3),
            "p95": round(percentile(neo_ms, 95), 3),
            "max": round(max(neo_ms), 3),
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--edges", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--synthetic", type=int, nargs="*", default=[1000, 5000])
    parser.add_argument("--container", default="nrv-scalerca-neo4j")
    args = parser.parse_args()
    real = json.loads(args.edges.read_text())
    driver = GraphDatabase.driver(URI)
    for _ in range(60):
        try:
            driver.verify_connectivity()
            break
        except Exception:
            time.sleep(2)
    results = []
    for system, pairs in real.items():
        edges = [tuple(p) for p in pairs]
        starts = sorted({a for a, _ in edges})
        results.append(measure(driver, f"real-{system}", edges, starts))
    for size in args.synthetic:
        edges = synthetic(size, 2.1)
        starts = random.Random(1).sample(sorted({a for a, _ in edges}), 20)
        results.append(measure(driver, f"synthetic-{size}", edges, starts))
    stats = subprocess.run(
        ["docker", "stats", "--no-stream", "--format", "{{.MemUsage}} {{.CPUPerc}}", args.container],
        capture_output=True,
        text=True,
        check=False,
    ).stdout.strip()
    args.out.write_text(json.dumps({"container_stats_after": stats, "results": results}, indent=1))
    print(json.dumps(results, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
