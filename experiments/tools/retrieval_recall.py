"""Incident 검색 Recall@10 측정 (ADR-0016 후속): PostgreSQL 전문 검색 Top-10 품질.

평가기 측 도구. 질의 = 과거 Incident 문서, 정답 = 같은 시나리오(같은 장애 메커니즘)의 다른 실행 Incident.
- 미래 문서 제외: 질의 Incident 종료 시각 이전에 종료된 문서만 (`before`).
- 같은 실행 제외: 같은 run의 Incident는 정답에서 제외 (`exclude_run`).
- 정답 정의: 실행의 정답 파일 `scenario_id`가 같은 다른 실행의 Incident. 운영에서 "같은 장애 유형"을 정답으로 보는 가정.

사용:
  uv run --project intelligence python experiments/tools/retrieval_recall.py --schema retrieval_eval \
      --runs-dir experiments/runs --ground-truth-dir evaluation/ground-truth --k 10
"""

import argparse
import json
from collections import Counter
from pathlib import Path

from incident_intelligence.correlation.domain.fingerprint import FingerprintMethod
from incident_intelligence.persistence.database import connect
from incident_intelligence.retrieval.adapters.ollama_embedding import OllamaEmbedding
from incident_intelligence.retrieval.adapters.postgres_full_text_incident_matcher import (
    PostgresFullTextIncidentMatcher,
    PostgresVectorIncidentMatcher,
)

ROOT = Path(__file__).resolve().parents[2]


def scenario_labels(ground_truth_dir: Path) -> dict[str, str]:
    labels: dict[str, str] = {}
    for path in ground_truth_dir.glob("*.json"):
        content = json.loads(path.read_text(encoding="utf-8"))
        scenario = content.get("scenario_id")
        run_id = content.get("run_id")
        if scenario and run_id:
            labels[run_id] = scenario
    return labels


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--schema", required=True, help="Incident 문서가 적재된 스키마")
    parser.add_argument("--ground-truth-dir", type=Path, default=ROOT / "evaluation" / "ground-truth")
    parser.add_argument("--k", type=int, default=10)
    parser.add_argument("--matcher", choices=("fulltext", "vector", "hybrid"), default="fulltext")
    parser.add_argument("--dsn", help="vector: pgvector DB 접속 URL (기본 intelligence DB)")
    parser.add_argument(
        "--out", type=Path, help="질의별 결과 JSON (기본 experiments/runs/retrieval-recall/<schema>.json)"
    )
    parser.add_argument("--skip-empty", action="store_true", help="빈 문서 질의 제외 (모집단 고정)")
    parser.add_argument(
        "--query-mode",
        choices=("document", "first-line"),
        default="document",
        help="질의 텍스트: 문서 전체 또는 첫 줄(짧은 검색어 모사)",
    )
    args = parser.parse_args(argv)

    labels = scenario_labels(args.ground_truth_dir)
    out_path = args.out or ROOT / "experiments" / "runs" / "retrieval-recall" / f"{args.schema}.json"
    results = []
    with connect(args.dsn, schema=args.schema) as connection:
        fulltext = PostgresFullTextIncidentMatcher(connection)
        vector = PostgresVectorIncidentMatcher(connection, OllamaEmbedding().embed)

        def find(document: str, resolved_at, run_id: str):
            if args.matcher == "vector":
                return vector.find_similar(
                    FingerprintMethod.A4, document, limit=args.k, before=resolved_at, exclude_run=run_id
                )
            if args.matcher == "hybrid":
                # Reciprocal Rank Fusion (RRF, k=60): 전문·임베딩 순위를 합침 (점수 스케일 차이 제거)
                scores: dict[object, float] = {}
                matches_by_id: dict[object, object] = {}
                for ranked in (
                    fulltext.find_similar(
                        FingerprintMethod.A4,
                        document,
                        limit=args.k * 5,
                        before=resolved_at,
                        exclude_run=run_id,
                    ),
                    vector.find_similar(
                        FingerprintMethod.A4,
                        document,
                        limit=args.k * 5,
                        before=resolved_at,
                        exclude_run=run_id,
                    ),
                ):
                    for rank, match in enumerate(ranked, start=1):
                        key = match.incident.incident_id
                        scores[key] = scores.get(key, 0.0) + 1.0 / (60 + rank)
                        matches_by_id.setdefault(key, match)
                ordered = sorted(scores, key=lambda key: scores[key], reverse=True)
                return [matches_by_id[key] for key in ordered[: args.k]]
            return fulltext.find_similar(
                FingerprintMethod.A4, document, limit=args.k, before=resolved_at, exclude_run=run_id
            )

        rows = connection.execute(
            "SELECT i.incident_id, i.run_id, i.resolved_at, d.document FROM incident i"
            " JOIN incident_document d ON d.incident_id = i.incident_id"
            " WHERE i.method = %s AND i.status = 'RESOLVED' AND i.resolved_at IS NOT NULL",
            (FingerprintMethod.A4.value,),
        ).fetchall()
        for incident_id, run_id, resolved_at, document in rows:
            if args.skip_empty and not document.strip():
                continue
            expected = labels.get(run_id)
            query = document.splitlines()[0][:200] if args.query_mode == "first-line" else document
            if args.query_mode == "first-line" and not query.strip():
                continue
            matches = find(query, resolved_at, run_id)
            hits = [labels.get(match.incident.run_id) for match in matches]
            results.append(
                {
                    "incident_id": str(incident_id),
                    "run_id": run_id,
                    "scenario": expected,
                    "top": hits,
                    "recall_at_1": bool(hits[:1] and hits[0] == expected),
                    "recall_at_k": any(hit == expected for hit in hits),
                }
            )

    queries = [r for r in results if r["scenario"]]
    recall1 = sum(r["recall_at_1"] for r in queries) / len(queries) if queries else None
    recallk = sum(r["recall_at_k"] for r in queries) / len(queries) if queries else None
    misses = Counter(r["scenario"] for r in queries if not r["recall_at_k"])
    summary = {
        "schema": args.schema,
        "k": args.k,
        "matcher": args.matcher,
        "queries": len(queries),
        "recall_at_1": recall1,
        "recall_at_k": recallk,
        "misses_by_scenario": dict(misses),
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        json.dumps({"summary": summary, "queries": results}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
