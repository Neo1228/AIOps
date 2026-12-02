import hashlib
import json
import math
import pathlib

records = json.load(
    open(pathlib.Path(__file__).resolve().parents[1] / "runs" / "retrieval-recall" / "fusion_records.json")
)
FEATS = ["fts_rank", "vec_rank", "fts_score", "vec_score", "overlap", "rrf"]


def split(run):
    return int(hashlib.md5(run.encode()).hexdigest(), 16) % 10 < 7


train = [r for r in records if split(r["run_id"]) and r["items"]]
test = [r for r in records if not split(r["run_id"]) and r["items"]]


def vec(item):
    return [float(item[f]) for f in FEATS]


means = [
    sum(vec(i)[j] for r in train for i in r["items"]) / sum(len(r["items"]) for r in train)
    for j in range(len(FEATS))
]
stds = []
for j in range(len(FEATS)):
    vals = [vec(i)[j] for r in train for i in r["items"]]
    m = sum(vals) / len(vals)
    stds.append(math.sqrt(sum((v - m) ** 2 for v in vals) / len(vals)) or 1.0)


def norm(v):
    return [(x - means[j]) / stds[j] for j, x in enumerate(v)]


w = [0.0] * len(FEATS)
b = 0.0
lr = 0.5
l2 = 1e-3
for _epoch in range(400):
    for r in train:
        for item in r["items"]:
            x = norm(vec(item))
            z = b + sum(wi * xi for wi, xi in zip(w, x, strict=False))
            p = 1 / (1 + math.exp(-max(-30, min(30, z))))
            err = p - item["label"]
            for j in range(len(w)):
                w[j] -= lr * (err * x[j] + l2 * w[j])
            b -= lr * err


def evaluate(rows, scorer):
    hits = 0
    cand = 0
    hits_c = 0
    n = 0
    for r in rows:
        n += 1
        ranked = sorted(r["items"], key=scorer, reverse=True)[:10]
        ok = any(i["label"] for i in ranked)
        hits += ok
        if any(i["label"] for i in r["items"]):
            cand += 1
            hits_c += ok
    return n, hits / n, cand, hits_c / cand if cand else None


def learned(item):
    x = norm(vec(item))
    z = b + sum(wi * xi for wi, xi in zip(w, x, strict=False))
    return 1 / (1 + math.exp(-max(-30, min(30, z))))


def by_fts(item):
    return -item["fts_rank"]


def by_rrf(item):
    return item["rrf"]


for name, rows in [("train", train), ("eval", test)]:
    for label, sc in [("learned", learned), ("rrf", by_rrf), ("fts", by_fts)]:
        n, r1, c, rc = evaluate(rows, sc)
        print(
            name,
            label,
            "n",
            n,
            "recall10",
            round(r1, 3),
            "cand",
            c,
            "recall10_cand",
            round(rc, 3) if rc else None,
        )
print("weights", [round(x, 3) for x in w], "b", round(b, 3))
