"""분석 결과 내보내기 JSONL 읽기 (공유 계약: contracts/events/judgment-export.v1.schema.json).

선택 필드(`OPTIONAL_FIELDS`, a7 근거·a4 검색 점수)는 채점 미사용이라 읽지 않음. 필수 필드만 있는 Phase 1 줄과 호환.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from aiops_evaluation.adapters.timestamps import parse_timestamp
from aiops_evaluation.domain.judgment import Judgment, JudgmentError

REQUIRED_FIELDS = (
    "event_id",
    "run_id",
    "source",
    "observed_at",
    "service",
    "error_code",
    "category",
    "method",
    "fingerprint",
    "incident_id",
    "decision",
    "repeat_of",
    "processing_ms",
    "llm_tokens",
)
OPTIONAL_FIELDS = ("root_cause_candidate", "evidence_ref", "match_score")


def parse_judgment(record: dict[str, Any]) -> Judgment:
    missing = [name for name in REQUIRED_FIELDS if name not in record]
    if missing:
        raise JudgmentError(f"missing fields {missing}")
    llm_tokens = record["llm_tokens"]
    if isinstance(llm_tokens, bool) or not isinstance(llm_tokens, int):
        raise JudgmentError(f"llm_tokens must be an integer: {llm_tokens!r}")
    processing_ms = record["processing_ms"]
    if isinstance(processing_ms, bool) or not isinstance(processing_ms, int | float):
        raise JudgmentError(f"processing_ms must be a number: {processing_ms!r}")
    return Judgment(
        event_id=str(record["event_id"]),
        run_id=str(record["run_id"]),
        source=str(record["source"]),
        observed_at=parse_timestamp(str(record["observed_at"])),
        service=str(record["service"]),
        error_code=record["error_code"],
        category=record["category"],
        method=str(record["method"]),
        fingerprint=str(record["fingerprint"]),
        incident_id=record["incident_id"],
        decision=str(record["decision"]),
        repeat_of=record["repeat_of"],
        processing_ms=float(processing_ms),
        llm_tokens=llm_tokens,
    )


def read_judgments(path: Path) -> Iterator[Judgment]:
    with path.open(encoding="utf-8") as file:
        for number, line in enumerate(file, start=1):
            if not line.strip():
                continue
            try:
                yield parse_judgment(json.loads(line))
            except (json.JSONDecodeError, JudgmentError, ValueError, TypeError) as exc:
                raise JudgmentError(f"{path}:{number}: {exc}") from exc
