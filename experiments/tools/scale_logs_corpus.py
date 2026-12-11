"""EXP-0112 측정 2 준비: Loghub-2.0 5개 코퍼스(HDFS·BGL·Thunderbird·OpenStack·Spark)에서 중첩 표본 코퍼스와 질의 집합 생성.

출력(`--out`, 저장소 밖): `corpus.tsv`(PostgreSQL COPY 텍스트 형식), `queries.jsonl`, `meta.json`.
- 중첩 표본: 계층 1M ⊂ 5M ⊂ 10M(기본). 자연 분포 무작위 표본 + 템플릿마다 최대 3줄 보장(희귀 템플릿 유지)
- 질의: 정답 템플릿 출현 4회 이상 템플릿에서 균등 무작위 1,000개를 뽑고, 템플릿마다 줄 1개를 코퍼스에서 제외(held-out)
- 정답: 같은 데이터셋·같은 EventTemplate(전역 템플릿 번호 gid). 질의 가중치는 템플릿 균등이라 희귀 템플릿이 다수
- `tenant`: 줄 번호 기반 합성 속성 1,000종(필터 벡터 검색 시험용, 실제 데이터 아님)

사용: uv run --project intelligence --with numpy python experiments/tools/scale_logs_corpus.py \
        --data ~/.local/state/aiops/datasets/loghub2 --out ~/.local/state/aiops/datasets/loghub2/derived
"""

import argparse
import csv
import gzip
import json
import sys
from array import array
from pathlib import Path

import numpy as np

csv.field_size_limit(sys.maxsize)
DATASETS = ["HDFS", "BGL", "Spark", "Thunderbird", "OpenStack"]
SEED = 112


def rows(path: Path):
    with gzip.open(path, "rt", encoding="utf-8", newline="") as handle:
        reader = csv.reader(handle)
        next(reader)
        yield from reader


def copy_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("\t", "\\t").replace("\n", "\\n").replace("\r", "\\r")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--tiers", type=int, nargs="+", default=[1_000_000, 5_000_000, 10_000_000])
    parser.add_argument("--queries", type=int, default=1000)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)

    gid = array("i")
    dataset_of_line = array("b")
    template_text: list[tuple[int, str]] = []
    dataset_start = []
    for d_index, name in enumerate(DATASETS):
        path = args.data / name / name / f"{name}_full.log_structured.csv.gz"
        local: dict[str, int] = {}
        dataset_start.append(len(gid))
        for _, _content, _event_id, template in rows(path):
            index = local.get(template)
            if index is None:
                index = len(template_text)
                local[template] = index
                template_text.append((d_index, template))
            gid.append(index)
            dataset_of_line.append(d_index)
        print(name, "lines so far", len(gid), "templates so far", len(template_text), flush=True)
    total = len(gid)
    gids = np.frombuffer(gid, dtype=np.int32)
    n_templates = len(template_text)
    occurrences = np.bincount(gids, minlength=n_templates)

    rng = np.random.default_rng(SEED)
    key = rng.random(total)
    order = np.lexsort((key, gids))  # 템플릿별, 키 순
    sorted_gid = gids[order]
    first_of_template = np.r_[0, np.flatnonzero(sorted_gid[1:] != sorted_gid[:-1]) + 1]
    template_ids = sorted_gid[first_of_template]
    eligible = template_ids[occurrences[template_ids] >= 4]
    chosen = rng.choice(eligible, size=min(args.queries, len(eligible)), replace=False)
    chosen_set = np.zeros(n_templates, dtype=bool)
    chosen_set[chosen] = True
    query_lines = {}
    for position, template in zip(first_of_template, template_ids, strict=True):
        if chosen_set[template]:
            query_lines[int(order[position])] = int(template)
    is_query = np.zeros(total, dtype=bool)
    is_query[list(query_lines)] = True
    # 템플릿마다 질의 후보 다음 3줄 보장(키를 사실상 0으로)
    for offset in (1, 2, 3):
        positions = first_of_template + offset
        valid = positions < total
        positions = positions[valid]
        same = sorted_gid[positions] == template_ids[valid]
        key[order[positions[same]]] *= 1e-9
    key[is_query] = np.inf
    tier_of = np.zeros(total, dtype=np.int8)
    thresholds = {}
    for size in sorted(args.tiers):
        threshold = np.partition(key, size - 1)[size - 1]
        thresholds[size] = float(threshold)
    for tier_index, size in reversed(list(enumerate(sorted(args.tiers), start=1))):
        tier_of[key <= thresholds[size]] = tier_index
    tier_of[is_query] = 0
    print(
        "tier counts",
        [int(((tier_of > 0) & (tier_of <= t)).sum()) for t in range(1, len(args.tiers) + 1)],
        flush=True,
    )

    per_tier_template = [
        np.bincount(gids[(tier_of > 0) & (tier_of <= t)], minlength=n_templates)
        for t in range(1, len(args.tiers) + 1)
    ]
    with (
        open(args.out / "corpus.tsv", "w", encoding="utf-8") as corpus,
        open(args.out / "queries.jsonl", "w", encoding="utf-8") as queries,
    ):
        line_number = 0
        for d_index, name in enumerate(DATASETS):
            path = args.data / name / name / f"{name}_full.log_structured.csv.gz"
            for _, content, _event_id, _template in rows(path):
                tier = int(tier_of[line_number])
                if tier:
                    tenant = (line_number * 2654435761) % 1000
                    corpus.write(
                        f"{line_number}\t{tier}\t{d_index}\t{gids[line_number]}\t{tenant}\t{copy_escape(content)}\n"
                    )
                elif line_number in query_lines:
                    queries.write(
                        json.dumps(
                            {
                                "line": line_number,
                                "dataset": d_index,
                                "gid": int(gids[line_number]),
                                "text": content,
                                "relevant_by_tier": [int(p[gids[line_number]]) for p in per_tier_template],
                            },
                            ensure_ascii=False,
                        )
                        + "\n"
                    )
                line_number += 1
    meta = {
        "seed": SEED,
        "datasets": DATASETS,
        "dataset_lines": {
            name: int((dataset_start[i + 1] if i + 1 < len(DATASETS) else total) - dataset_start[i])
            for i, name in enumerate(DATASETS)
        },
        "total_lines": total,
        "total_templates": n_templates,
        "eligible_query_templates": int(len(eligible)),
        "queries": len(query_lines),
        "tiers": sorted(args.tiers),
        "tier_lines": [int(((tier_of > 0) & (tier_of <= t)).sum()) for t in range(1, len(args.tiers) + 1)],
        "tier_templates_present": [int((p > 0).sum()) for p in per_tier_template],
        "templates": [[d, t[:200], int(occurrences[i])] for i, (d, t) in enumerate(template_text)],
    }
    (args.out / "meta.json").write_text(json.dumps(meta, ensure_ascii=False))
    print({k: v for k, v in meta.items() if k != "templates"})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
