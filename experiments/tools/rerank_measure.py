"""FTS 상위 50 후보를 FlashRank 교차부호화로 재정렬한 Recall@10 측정 (ADR-0018).

측정 전용. flashrank·psycopg[binary]를 저장소 의존성에 넣지 않고 `uv run --with`로 실행한다.
라벨 = 정답 파일 scenario_id, 후보 = 같은 시나리오의 다른 실행 Incident.

  uv run --project intelligence --with flashrank --with "psycopg[binary]" python experiments/tools/rerank_measure.py
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "intelligence" / "src"))

import psycopg  # noqa: E402
from flashrank import Ranker, RerankRequest  # noqa: E402
from incident_intelligence.correlation.domain.fingerprint import FingerprintMethod  # noqa: E402
from incident_intelligence.retrieval.adapters.postgres_full_text_incident_matcher import (  # noqa: E402
    PostgresFullTextIncidentMatcher,
)

DSN = "postgresql://intelligence:intelligence@localhost:5433/intelligence"
SCHEMA = "retrieval_eval2"
K = 10
CANDIDATES = 50

labels = {}
for path in (ROOT / "evaluation" / "ground-truth").glob("*.json"):
    try:
        content = json.loads(path.read_text())
    except json.JSONDecodeError:
        continue
    if content.get("run_id") and content.get("scenario_id"):
        labels[content["run_id"]] = content["scenario_id"]

with psycopg.connect(DSN, autocommit=True, options=f"-c search_path={SCHEMA}") as connection:
    documents = {
        str(row[0]): row[1]
        for row in connection.execute(
            "SELECT incident_id, document FROM incident_document WHERE length(document) > 0"
        ).fetchall()
    }
    rows = connection.execute(
        "SELECT i.incident_id, i.run_id, i.resolved_at, d.document FROM incident i"
        " JOIN incident_document d ON d.incident_id = i.incident_id"
        " WHERE i.method = 'a4' AND i.status = 'RESOLVED' AND i.resolved_at IS NOT NULL"
        " AND length(d.document) > 0"
    ).fetchall()
    ranker = Ranker(model_name="ms-marco-TinyBERT-L-2-v2", cache_dir="/tmp/flashrank")
    results = []
    for number, (_incident_id, run_id, resolved_at, document) in enumerate(rows, 1):
        candidates = PostgresFullTextIncidentMatcher(connection).find_similar(
            FingerprintMethod.A4, document, limit=CANDIDATES, before=resolved_at, exclude_run=run_id
        )
        if not candidates:
            results.append({"recall_at_1": False, "recall_at_k": False, "scenario": labels.get(run_id)})
            continue
        passages = [
            {"id": str(match.incident.incident_id), "text": documents[str(match.incident.incident_id)]}
            for match in candidates
        ]
        reranked = ranker.rerank(RerankRequest(query=document, passages=passages))
        hits = [
            labels.get(next(m.incident.run_id for m in candidates if str(m.incident.incident_id) == r["id"]))
            for r in reranked[:K]
        ]
        expected = labels.get(run_id)
        results.append(
            {
                "scenario": expected,
                "recall_at_1": bool(hits[:1] and hits[0] == expected),
                "recall_at_k": any(hit == expected for hit in hits),
            }
        )
        if number % 100 == 0:
            print(number, flush=True)

queries = [r for r in results if r["scenario"]]
summary = {
    "matcher": "fulltext+flashrank",
    "k": K,
    "candidates": CANDIDATES,
    "queries": len(queries),
    "recall_at_1": sum(r["recall_at_1"] for r in queries) / len(queries),
    "recall_at_k": sum(r["recall_at_k"] for r in queries) / len(queries),
}
out = ROOT / "experiments" / "runs" / "retrieval-recall" / "rerank_flashrank.json"
out.parent.mkdir(parents=True, exist_ok=True)
out.write_text(json.dumps({"summary": summary, "results": results}, ensure_ascii=False, indent=2) + "\n")
print(json.dumps(summary))
