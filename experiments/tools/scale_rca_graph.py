"""서비스 의존 그래프 전파 규칙 평가 (EXP-0114 도입 검토: 그래프 탐색). 정답을 읽지 않는다 (평가기가 채점).

그래프 = 같은 시스템 trace 전체의 caller→callee 서비스 간선 합집합 (토폴로지 저장소 대역, 변환된 trace가 있는 사례의 모든 span).
방식 (후보 = 지표 이상 점수 상위 `--top` 서비스, 점수 = `scale_rca_llm.robust_scores`의 최대 z):
  - `anomaly_top`          후보를 점수 순으로 (그래프 없음, 기준)
  - `graph_direct`         직접 callee 중 후보가 있는 서비스를 뒤로 (호출자는 피호출자 이상의 증상이라는 전파 규칙, 1단계)
  - `graph_transitive`     같은 규칙, 도달 가능한 모든 하위 callee (깊이 제한 없음)
후보 순위 뒤에 점수 순 나머지를 이어 붙임. 그래프 질의 시간(BFS)을 사례별로 기록한다.
간선 목록은 `--dump-edges`로 JSON 저장 (Neo4j·재귀 CTE 시간 비교 입력).

사용: uv run --project intelligence python experiments/tools/scale_rca_graph.py --out <jsonl> [--top 8] [--dump-edges <json>]
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections import defaultdict, deque
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent))
import scale_rca_llm as llm  # noqa: E402
import scale_rca_run as run  # noqa: E402

TRACE_BEFORE_ALERT_ONLY = False


def case_edges(case_dir: Path) -> set[tuple[str, str]]:
    spans = list(run.read_spans(case_dir / "traces.jsonl.gz"))
    by_id = {s.span_id: s for s in spans}
    return {
        (by_id[s.parent_span_id].service, s.service)
        for s in spans
        if s.parent_span_id in by_id and by_id[s.parent_span_id].service != s.service
    }


def reachable(graph: dict[str, set[str]], start: str, depth: int | None) -> set[str]:
    seen = {start}
    queue = deque([(start, 0)])
    while queue:
        node, level = queue.popleft()
        if depth is not None and level >= depth:
            continue
        for child in graph.get(node, ()):
            if child not in seen:
                seen.add(child)
                queue.append((child, level + 1))
    seen.discard(start)
    return seen


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--top", type=int, default=8)
    parser.add_argument("--dump-edges", type=Path)
    args = parser.parse_args()
    traced = sorted(p.name for p in run.WORK.iterdir() if (p / "traces.jsonl.gz").is_file())
    kinds: dict[str, str] = {}
    edges: dict[str, set[tuple[str, str]]] = defaultdict(set)
    started = time.perf_counter()
    for case_id in traced:
        meta = json.loads((run.WORK / case_id / "meta.json").read_text())
        kinds[case_id] = meta["system_kind"]
        edges[meta["system_kind"]] |= case_edges(run.WORK / case_id)
    build_ms = (time.perf_counter() - started) * 1000
    graphs = {kind: defaultdict(set) for kind in edges}
    for kind, pairs in edges.items():
        for caller, callee in pairs:
            graphs[kind][caller].add(callee)
    print(
        {kind: (len({n for e in pairs for n in e}), len(pairs)) for kind, pairs in edges.items()},
        f"build_ms={build_ms:.0f}",
        file=sys.stderr,
    )
    if args.dump_edges:
        args.dump_edges.write_text(json.dumps({k: sorted(v) for k, v in edges.items()}))
    with args.out.open("w", encoding="utf-8") as handle:
        for case_id in traced:
            case = run.load_case(run.WORK / case_id)
            scores = llm.robust_scores(case)
            ranked = sorted(scores, key=lambda s: (-scores[s][0][0], s))
            top = ranked[: args.top]
            graph = graphs[kinds[case_id]]
            for method, depth in (("anomaly_top", -1), ("graph_direct", 1), ("graph_transitive", None)):
                started = time.perf_counter()
                if depth == -1:
                    order = top
                else:
                    downstream = {s: reachable(graph, s, depth) for s in top}
                    order = sorted(top, key=lambda s: (bool(downstream[s] & set(top)), top.index(s)))
                ranking = order + [s for s in ranked if s not in order]
                ms = (time.perf_counter() - started) * 1000
                handle.write(
                    json.dumps(
                        {
                            "case_id": case_id,
                            "method": method,
                            "mode": "windowed",
                            "ranking": ranking[:10],
                            "abstained": not ranking,
                            "total_ms": round(ms, 4),
                            "cpu_ms": round(ms, 4),
                            "error": None,
                        }
                    )
                    + "\n"
                )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
