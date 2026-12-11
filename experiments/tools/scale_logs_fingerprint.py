"""EXP-0112 측정 1: 지문 A1·A2의 Loghub-2.0 정답 템플릿 대비 정확도.

운영 코드 경로 `incident_intelligence.correlation.domain.fingerprint`(`fingerprint`, `normalize_message`)를 그대로 사용한다.
Loghub-2.0 구조화 CSV(`Content`, `EventId`, `EventTemplate`)의 `Content`를 Event 메시지로, 정답 템플릿 = `EventTemplate`.
오류 코드는 Loghub에 없으므로 빈 문자열(운영 코드와 같은 `code or ""`).

지표: 정답 템플릿 분할(partition)과 지문 분할의 비교.
- 그룹핑 정확도 GA: 지문 그룹이 정답 템플릿 하나와 라인 집합까지 같은 그룹에 속한 라인 비율 (Loghub-2.0 정의)
- 오병합률(false merge rate): 정답 템플릿 2종 이상을 섞은 지문 그룹 비율(그룹 기준), 그 그룹에 속한 라인 비율, 소수 템플릿 라인 비율
- 과분할: 템플릿당 지문 수, 지문이 1개인 템플릿 비율
- 템플릿 정확도: 지문 1개로 순수하게 대응되는 정답 템플릿 비율

사용: uv run --project intelligence --with numpy python experiments/tools/scale_logs_fingerprint.py \
        --data ~/.local/state/aiops/datasets/loghub2 --dataset HDFS --out docs/evidence/2026-12-12/scale-logs/fingerprint
"""

import argparse
import csv
import gzip
import json
import re
import sys
import time
import uuid
from array import array
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path

import numpy as np
from incident_intelligence.correlation.domain.fingerprint import (
    SEPARATOR,
    FingerprintMethod,
    fingerprint,
    normalize_message,
)
from incident_intelligence.ingestion.domain.event import Event

csv.field_size_limit(sys.maxsize)
EPOCH = datetime(2026, 1, 1, tzinfo=UTC)


@lru_cache(maxsize=300_000)
def a2_key(content: str) -> int:
    return hash(f"{SEPARATOR}{normalize_message(content)}")


TOKEN_WITH_VARIABLE = re.compile(r"\S*(?:\d|<(?:num|hex|uuid|time)>)\S*")


@lru_cache(maxsize=300_000)
def a2x_key(content: str) -> int:
    """실험 변형(운영 코드 아님): A2 치환 뒤 숫자·치환 표지를 포함한 공백 구분 토큰 전체를 `<*>`로 대체."""
    return hash(f"{SEPARATOR}{TOKEN_WITH_VARIABLE.sub('<*>', normalize_message(content))}")


def a1_key(content: str) -> int:
    return hash(f"{SEPARATOR}{content}")


def event_of(content: str) -> Event:
    return Event(
        event_id=uuid.UUID(int=0),
        run_id="loghub",
        source="loghub:0",
        observed_at=EPOCH,
        service="loghub",
        message=content,
    )


def rows(path: Path):
    with gzip.open(path, "rt", encoding="utf-8", newline="") as handle:
        reader = csv.reader(handle)
        next(reader)
        yield from reader


def analyse(hashes: np.ndarray, truth: np.ndarray, n_templates: int) -> dict:
    lines = len(hashes)
    unique_hashes, first_index, inverse = np.unique(hashes, return_index=True, return_inverse=True)
    n_groups = len(unique_hashes)
    pair = inverse.astype(np.int64) * n_templates + truth.astype(np.int64)
    pair_unique, pair_count = np.unique(pair, return_counts=True)
    group_of_pair = pair_unique // n_templates
    template_of_pair = pair_unique % n_templates
    group_templates = np.bincount(group_of_pair, minlength=n_groups)
    template_groups = np.bincount(template_of_pair, minlength=n_templates)
    group_size = np.bincount(inverse, minlength=n_groups)
    present = template_groups > 0
    pure_group_pair = group_templates[group_of_pair] == 1
    correct = pure_group_pair & (template_groups[template_of_pair] == 1)
    group_accuracy = float(pair_count[correct].sum()) / lines
    merged_groups = group_templates >= 2
    # 그룹별 최대 템플릿 라인 수 (pair_unique는 그룹 순 정렬)
    starts = np.flatnonzero(np.r_[True, group_of_pair[1:] != group_of_pair[:-1]])
    group_max = np.maximum.reduceat(pair_count, starts)
    minority_lines = int((group_size - group_max).sum())
    pure_one_to_one = int((present & (template_groups == 1)).sum())
    # 지문 1개 + 그 그룹이 순수한 템플릿
    pure_template = np.zeros(n_templates, dtype=bool)
    pure_template[template_of_pair[correct]] = True
    present_count = int(present.sum())
    minority_per_group = group_size - group_max
    top_merged = np.argsort(-minority_per_group)[:8]
    top = []
    for g in top_merged:
        if minority_per_group[g] == 0:
            break
        rows_of_g = np.flatnonzero(group_of_pair == g)
        order = rows_of_g[np.argsort(-pair_count[rows_of_g])][:4]
        top.append(
            {
                "group_lines": int(group_size[g]),
                "group_templates": int(group_templates[g]),
                "minority_lines": int(minority_per_group[g]),
                "first_line_index": int(first_index[g]),
                "templates": [[int(template_of_pair[i]), int(pair_count[i])] for i in order],
            }
        )
    ng = template_groups[present]
    fragmented = []
    for template in np.argsort(-template_groups)[:4]:
        rows_of_t = np.flatnonzero(template_of_pair == template)
        order_t = rows_of_t[np.argsort(-pair_count[rows_of_t])][:3]
        fragmented.append(
            {
                "template": int(template),
                "fingerprints": int(template_groups[template]),
                "lines": int(pair_count[rows_of_t].sum()),
                "first_line_indexes": [int(first_index[group_of_pair[i]]) for i in order_t],
            }
        )
    return {
        "lines": lines,
        "truth_templates": present_count,
        "fingerprint_groups": int(n_groups),
        "grouping_accuracy": group_accuracy,
        "false_merge_group_rate": float(merged_groups.sum()) / n_groups,
        "false_merge_groups": int(merged_groups.sum()),
        "false_merge_line_rate": float(group_size[merged_groups].sum()) / lines,
        "minority_line_rate": minority_lines / lines,
        "templates_one_fingerprint_rate": pure_one_to_one / present_count,
        "template_accuracy_pure_one_to_one": float(pure_template[present].sum()) / present_count,
        "fingerprints_per_template_mean": float(ng.mean()),
        "fingerprints_per_template_median": float(np.median(ng)),
        "fingerprints_per_template_max": int(ng.max()),
        "groups_per_template_ratio": n_groups / present_count,
        "top_merged": top,
        "top_fragmented": fragmented,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--dataset", required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--limit", type=int, default=0, help="앞쪽 N행만(시험용)")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    path = args.data / args.dataset / args.dataset / f"{args.dataset}_full.log_structured.csv.gz"
    started = time.time()
    template_index: dict[str, int] = {}
    template_text: list[str] = []
    h1 = array("q")
    h2 = array("q")
    h3 = array("q")
    truth = array("i")
    consistency_sample = []
    for number, (_, content, _event_id, template) in enumerate(rows(path)):
        if args.limit and number >= args.limit:
            break
        index = template_index.get(template)
        if index is None:
            index = len(template_text)
            template_index[template] = index
            template_text.append(template)
        h1.append(a1_key(content))
        h2.append(a2_key(content))
        h3.append(a2x_key(content))
        truth.append(index)
        if number % 20_011 == 0:
            consistency_sample.append((number, content))
    # 운영 `fingerprint()` 경로와 빠른 경로의 일치 검사 (표본)
    mismatches = 0
    for number, content in consistency_sample:
        event = event_of(content)
        if (
            hash(fingerprint(event, FingerprintMethod.A1)) != h1[number]
            or hash(fingerprint(event, FingerprintMethod.A2)) != h2[number]
        ):
            mismatches += 1
    n_templates = len(template_text)
    truth_array = np.frombuffer(truth, dtype=np.int32)
    result = {
        "dataset": args.dataset,
        "source": str(path.name),
        "run_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "consistency_sample": len(consistency_sample),
        "consistency_mismatches": mismatches,
        "a1": analyse(np.frombuffer(h1, dtype=np.int64), truth_array, n_templates),
        "a2": analyse(np.frombuffer(h2, dtype=np.int64), truth_array, n_templates),
        "a2x_experimental": analyse(np.frombuffer(h3, dtype=np.int64), truth_array, n_templates),
        "template_occurrences_top": sorted(
            ([template_text[i], int(c)] for i, c in enumerate(np.bincount(truth_array))), key=lambda x: -x[1]
        )[:5],
    }
    # 두 번째 읽기: 오병합 상위 그룹의 예시 내용
    want = {}
    for method in ("a1", "a2", "a2x_experimental"):
        for item in result[method]["top_merged"] + result[method]["top_fragmented"]:
            for index in item.get("first_line_indexes", [item.get("first_line_index")]):
                want.setdefault(index, []).append(item)
    for number, (_, content, _event_id, _template) in enumerate(rows(path)):
        if number in want:
            for item in want[number]:
                if "first_line_indexes" in item:
                    item.setdefault("examples", []).append(
                        {
                            "content": content[:160],
                            "a2": normalize_message(content)[:160],
                            "a2x": TOKEN_WITH_VARIABLE.sub("<*>", normalize_message(content))[:160],
                        }
                    )
                    if "template_text" not in item:
                        item["template_text"] = template_text[item["template"]][:160]
                    continue
                item["first_line_content"] = content[:200]
                item["templates"] = [[template_text[t][:160], c] for t, c in item["templates"]]
        if args.limit and number >= args.limit:
            break
    result["elapsed_seconds"] = round(time.time() - started, 1)
    (args.out / f"{args.dataset}.json").write_text(json.dumps(result, ensure_ascii=False, indent=1))
    print(json.dumps({k: result[k] for k in ("dataset", "consistency_mismatches", "elapsed_seconds")}))
    for method in ("a1", "a2", "a2x_experimental"):
        r = result[method]
        print(
            method,
            {
                k: (round(v, 4) if isinstance(v, float) else v)
                for k, v in r.items()
                if not k.startswith("top_")
            },
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
