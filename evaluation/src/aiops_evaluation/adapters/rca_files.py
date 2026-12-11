"""외부 데이터셋 근본 원인 정답(TSV)과 서비스 순위(JSONL) 읽기 (EXP-0114).

정답 TSV 열: case_id, suite, system, fault, root_cause_service, repetition, inject_time, split.
순위 JSONL 필수 필드: case_id, method, mode, ranking(서비스 이름 배열), abstained. 선택: total_ms, cpu_ms.
"""

from __future__ import annotations

import csv
import json
from collections.abc import Iterator
from pathlib import Path

from aiops_evaluation.domain.rca_ranking import RcaLabel, RcaPrediction, RcaRankingError

LABEL_COLUMNS = ("case_id", "suite", "system", "fault", "root_cause_service", "repetition", "split")
PREDICTION_FIELDS = ("case_id", "method", "mode", "ranking", "abstained")


def read_rca_labels(path: Path) -> dict[str, RcaLabel]:
    labels: dict[str, RcaLabel] = {}
    with path.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle, delimiter="\t")
        missing = [name for name in LABEL_COLUMNS if name not in (reader.fieldnames or ())]
        if missing:
            raise RcaRankingError(f"label file missing columns {missing}")
        for row in reader:
            label = RcaLabel(
                row["case_id"],
                row["suite"],
                row["system"],
                row["fault"],
                row["root_cause_service"],
                int(row["repetition"]),
                row["split"],
            )
            if label.case_id in labels:
                raise RcaRankingError(f"duplicate label {label.case_id}")
            labels[label.case_id] = label
    return labels


def _number(value: object) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise RcaRankingError(f"cost field must be a number: {value!r}")
    return float(value)


def read_rca_predictions(path: Path) -> Iterator[RcaPrediction]:
    with path.open(encoding="utf-8") as handle:
        for number, line in enumerate(handle, start=1):
            if not line.strip():
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError as exc:
                raise RcaRankingError(f"line {number}: invalid JSON") from exc
            missing = [name for name in PREDICTION_FIELDS if name not in record]
            if missing:
                raise RcaRankingError(f"line {number}: missing fields {missing}")
            if not isinstance(record["ranking"], list) or not all(
                isinstance(s, str) for s in record["ranking"]
            ):
                raise RcaRankingError(f"line {number}: ranking must be an array of strings")
            if not isinstance(record["abstained"], bool):
                raise RcaRankingError(f"line {number}: abstained must be a boolean")
            yield RcaPrediction(
                str(record["case_id"]),
                str(record["method"]),
                str(record["mode"]),
                tuple(record["ranking"]),
                record["abstained"],
                _number(record.get("total_ms")),
                _number(record.get("cpu_ms")),
            )
