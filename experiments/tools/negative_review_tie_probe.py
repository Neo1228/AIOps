"""EXP-0109 보강: pgvector 동점(거리 동일) 처리 순서에 따른 Recall@10 민감도. negative_review_retrieval.py 선행 실행(일회용 nrv-pg 적재) 필요.

사용: uv run --project intelligence python experiments/tools/negative_review_tie_probe.py
"""

import json
import sys

sys.path.insert(0, str(__import__("pathlib").Path(__file__).parent))
import psycopg
from negative_review_retrieval import DOCS, PG_DSN, load_labels

labels = load_labels()
docs = json.load(open(DOCS))
pg = psycopg.connect(PG_DSN, autocommit=True)
pg.execute("SET enable_indexscan=off")
pg.execute("SET enable_bitmapscan=off")


def run(order):
    hit = n = 0
    ties = 0
    for i, d in enumerate(docs):
        if not d["document"].strip() or d["run_id"] not in labels:
            continue
        rows = pg.execute(
            f"select id, emb <=> (select emb from d where id=%(i)s) as dist, run_id from d where resolved_at < %(t)s and run_id <> %(r)s order by {order} limit 10",
            {"i": i, "t": d["resolved_at"], "r": d["run_id"]},
        ).fetchall()
        exp = labels[d["run_id"]]
        n += 1
        hit += any(labels.get(r[2]) == exp for r in rows)
        if len(rows) > 1 and rows[0][1] == rows[1][1]:
            ties += 1
    return round(hit / n, 3), n, ties


for order in ("dist, id", "dist, id desc", "dist, resolved_at desc, id"):
    print(order, run(order))
