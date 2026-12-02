"""도메인 적응 순위 실험: 전문·임베딩 후보의 특징으로 학습한 순위 vs RRF (ADR-0018 후속).

실행 단위 train/eval 분리. 측정 전용.
  uv run --project intelligence python /tmp/learned_fusion.py
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "intelligence" / "src"))

import psycopg  # noqa: E402
from incident_intelligence.correlation.domain.fingerprint import FingerprintMethod  # noqa: E402
from incident_intelligence.retrieval.adapters.ollama_embedding import OllamaEmbedding  # noqa: E402
from incident_intelligence.retrieval.adapters.postgres_full_text_incident_matcher import (  # noqa: E402
    PostgresFullTextIncidentMatcher,
    PostgresVectorIncidentMatcher,
)

DSN = "postgresql://intelligence:intelligence@localhost:5435/intelligence"
SCHEMA = "retrieval_eval2,public"
CANDIDATES = 50
K = 10

labels = {}
for path in (ROOT / "evaluation" / "ground-truth").glob("*.json"):
    try:
        content = json.loads(path.read_text())
    except json.JSONDecodeError:
        continue
    if content.get("run_id") and content.get("scenario_id"):
        labels[content["run_id"]] = content["scenario_id"]


def words(text: str) -> set[str]:
    return {word for word in text.lower().replace("_", " ").split() if len(word) > 2}


embed = OllamaEmbedding().embed
records = []
with psycopg.connect(DSN, autocommit=True, options=f"-c search_path={SCHEMA}") as connection:
    fulltext = PostgresFullTextIncidentMatcher(connection)
    vector = PostgresVectorIncidentMatcher(connection, embed)
    rows = connection.execute(
        "SELECT i.incident_id, i.run_id, i.resolved_at, d.document FROM incident i"
        " JOIN incident_document d ON d.incident_id = i.incident_id"
        " WHERE i.method = 'a4' AND i.status = 'RESOLVED' AND i.resolved_at IS NOT NULL"
        " AND length(d.document) > 0"
    ).fetchall()
    documents = {
        str(row[0]): row[1]
        for row in connection.execute(
            "SELECT incident_id, document FROM incident_document WHERE length(document) > 0"
        ).fetchall()
    }
    for number, (_incident_id, run_id, resolved_at, document) in enumerate(rows, 1):
        fts = fulltext.find_similar(
            FingerprintMethod.A4, document, limit=CANDIDATES, before=resolved_at, exclude_run=run_id
        )
        vec = vector.find_similar(
            FingerprintMethod.A4, document, limit=CANDIDATES, before=resolved_at, exclude_run=run_id
        )
        candidates: dict[str, dict[str, float]] = {}
        for rank, match in enumerate(fts, 1):
            key = str(match.incident.incident_id)
            candidates.setdefault(key, {})["fts_rank"] = rank
            candidates.setdefault(key, {})["fts_score"] = match.score
        for rank, match in enumerate(vec, 1):
            key = str(match.incident.incident_id)
            candidates.setdefault(key, {})["vec_rank"] = rank
            candidates.setdefault(key, {})["vec_score"] = match.score
        run_ids = {str(match.incident.incident_id): match.incident.run_id for match in [*fts, *vec]}
        query_words = words(document)
        items = []
        for key, data in candidates.items():
            candidate_words = words(documents.get(key, ""))
            overlap = len(query_words & candidate_words) / max(1, len(query_words | candidate_words))
            items.append(
                {
                    "id": key,
                    "label": 1 if labels.get(run_ids.get(key)) == labels.get(run_id) else 0,
                    "fts_rank": data.get("fts_rank", CANDIDATES + 1),
                    "vec_rank": data.get("vec_rank", CANDIDATES + 1),
                    "fts_score": data.get("fts_score", 0.0),
                    "vec_score": data.get("vec_score", 0.0),
                    "overlap": overlap,
                    "rrf": 1.0 / (60 + data.get("fts_rank", CANDIDATES + 1))
                    + 1.0 / (60 + data.get("vec_rank", CANDIDATES + 1)),
                }
            )
        records.append({"run_id": run_id, "scenario": labels.get(run_id), "items": items})
        if number % 100 == 0:
            print("queries", number, flush=True)

out = ROOT / "experiments" / "runs" / "retrieval-recall" / "fusion_records.json"
out.parent.mkdir(parents=True, exist_ok=True)
json.dump(records, open(out, "w"))
print("done", len(records))
