"""분석 결과 내보내기 JSONL 읽기 (Phase 1 공유 계약: 내보내기 JSONL)."""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path
from typing import Any

from aiops_evaluation.domain.judgement import Judgement, JudgementError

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


def parse_timestamp(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def parse_judgement(record: dict[str, Any]) -> Judgement:
    missing = [name for name in REQUIRED_FIELDS if name not in record]
    if missing:
        raise JudgementError(f"missing fields {missing}")
    llm_tokens = record["llm_tokens"]
    if isinstance(llm_tokens, bool) or not isinstance(llm_tokens, int):
        raise JudgementError(f"llm_tokens must be an integer: {llm_tokens!r}")
    processing_ms = record["processing_ms"]
    if isinstance(processing_ms, bool) or not isinstance(processing_ms, int | float):
        raise JudgementError(f"processing_ms must be a number: {processing_ms!r}")
    return Judgement(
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


def read_judgements(path: Path) -> Iterator[Judgement]:
    with path.open(encoding="utf-8") as file:
        for number, line in enumerate(file, start=1):
            if not line.strip():
                continue
            try:
                yield parse_judgement(json.loads(line))
            except (json.JSONDecodeError, JudgementError, ValueError, TypeError) as exc:
                raise JudgementError(f"{path}:{number}: {exc}") from exc
