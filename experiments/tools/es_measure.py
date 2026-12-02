import json
import os
import pathlib
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[2]
docs = json.load(open(ROOT / "experiments" / "runs" / "retrieval-recall" / "es_docs.json"))
labels = {}
for p in os.listdir("evaluation/ground-truth"):
    try:
        d = json.load(open(ROOT / "evaluation" / "ground-truth" / p))
    except Exception:
        continue
    if d.get("run_id") and d.get("scenario_id"):
        labels[d["run_id"]] = d["scenario_id"]


def search(body):
    req = urllib.request.Request(
        "http://localhost:9200/incidents/_search",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read())


results = []
for n, d in enumerate(docs, 1):
    if not d["document"].strip():
        continue
    expected = labels.get(d["run_id"])
    body = {
        "size": 50,
        "query": {
            "bool": {
                "must": {"match": {"document": {"query": d["document"]}}},
                "filter": {"range": {"resolved_at": {"lt": d["resolved_at"]}}},
                "must_not": {"term": {"run_id": d["run_id"]}},
            }
        },
        "_source": ["run_id"],
    }
    hits = search(body)["hits"]["hits"]
    runs = [labels.get(h["_source"]["run_id"]) for h in hits]
    results.append(
        {
            "scenario": expected,
            "recall_at_1": bool(runs[:1] and runs[0] == expected),
            "recall_at_k": any(r == expected for r in runs),
            "top": runs[:10],
        }
    )
    if n % 150 == 0:
        print(n, flush=True)
q = [r for r in results if r["scenario"]]
summary = {
    "matcher": "elasticsearch-bm25",
    "k": 10,
    "queries": len(q),
    "recall_at_1": sum(r["recall_at_1"] for r in q) / len(q),
    "recall_at_k": sum(r["recall_at_k"] for r in q) / len(q),
}
open(ROOT / "experiments" / "runs" / "retrieval-recall" / "es666.json", "w").write(
    json.dumps({"summary": summary, "results": results}, ensure_ascii=False, indent=2)
)
print(json.dumps(summary))
