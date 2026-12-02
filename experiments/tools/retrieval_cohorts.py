"""검색 Recall@10을 정답 후보 수(코호트)별로 분해한다 (EXP-0026).

질의별 결과 JSON(전문·임베딩·RRF·재정렬·ES)을 읽고, 같은 시나리오의 이전 Incident 수로 구간을 나눠
방식별 Recall@10을 비교한다. 후보 수는 intelligence DB에서 계산한다.

  uv run --project intelligence python experiments/tools/retrieval_cohorts.py
"""

import json
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RESULTS = ROOT / "experiments" / "runs" / "retrieval-recall"
FILES = {
    "fulltext": "fts666.json",
    "vector": "vector666.json",
    "rrf": "hybrid666.json",
}  # 재정렬·ES 결과는 incident_id 미기록으로 코호트 분해 제외
BUCKETS = [(0, 0), (1, 4), (5, 19), (20, 10**9)]

labels: dict[str, str] = {}
for path in (ROOT / "evaluation" / "ground-truth").glob("*.json"):
    try:
        content = json.loads(path.read_text())
    except json.JSONDecodeError:
        continue
    if content.get("run_id") and content.get("scenario_id"):
        labels[content["run_id"]] = content["scenario_id"]
by_scenario: dict[str, list[str]] = defaultdict(list)
for run_id, scenario in labels.items():
    by_scenario[scenario].append(run_id)

from incident_intelligence.persistence.database import connect  # noqa: E402

candidate_counts: dict[str, int] = {}
with connect(
    "postgresql://intelligence:intelligence@localhost:5433/intelligence", schema="retrieval_eval2"
) as connection:
    for incident_id in {
        row["incident_id"]
        for name in FILES
        for row in json.loads((RESULTS / FILES[name]).read_text())["queries"]
    }:
        row = connection.execute(
            "SELECT run_id, resolved_at FROM incident WHERE incident_id = %s", (incident_id,)
        ).fetchone()
        if row is None:
            continue
        run_id, resolved_at = row
        count = connection.execute(
            "SELECT count(*) FROM incident i JOIN incident_document d USING (incident_id)"
            " WHERE i.method = 'a4' AND i.status = 'RESOLVED' AND i.resolved_at < %s"
            " AND i.run_id <> %s AND length(d.document) > 0 AND i.run_id = ANY(%s)",
            (resolved_at, run_id, by_scenario.get(labels.get(run_id, ""), [])),
        ).fetchone()[0]
        candidate_counts[incident_id] = int(count)


def bucket(count: int) -> str:
    for low, high in BUCKETS:
        if low <= count <= high:
            return "0" if high == 0 else f"{low}+" if high == 10**9 else f"{low}-{high}"
    return "?"


summary: dict[str, dict[str, dict[str, float | int]]] = {}
for name, filename in FILES.items():
    rows = json.loads((RESULTS / filename).read_text())["queries"]
    per_bucket: dict[str, list[bool]] = defaultdict(list)
    for row in rows:
        if row.get("scenario") is None:
            continue
        count = candidate_counts.get(row["incident_id"], 0)
        per_bucket[bucket(count)].append(bool(row["recall_at_k"]))
    summary[name] = {
        key: {"queries": len(values), "recall_at_k": sum(values) / len(values)}
        for key, values in sorted(per_bucket.items())
    }

out = RESULTS / "cohorts.json"
out.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n")
for name, buckets in summary.items():
    print(name, {key: (value["queries"], round(value["recall_at_k"], 3)) for key, value in buckets.items()})
