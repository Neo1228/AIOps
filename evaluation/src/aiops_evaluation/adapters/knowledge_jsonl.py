"""지식 후보 JSONL 읽기(계약 knowledge-export.v1)와 검토 결정 JSONL 쓰기(계약 knowledge-review.v1)."""

from __future__ import annotations

import json
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Any

from aiops_evaluation.adapters.timestamps import parse_timestamp
from aiops_evaluation.domain.knowledge import (
    CandidateSource,
    KnowledgeCandidate,
    KnowledgeError,
    ReviewDecision,
)

REQUIRED_FIELDS = ("knowledge_id", "kind", "version", "status", "claim_service", "sources")


def parse_candidate(record: dict[str, Any]) -> KnowledgeCandidate:
    missing = [name for name in REQUIRED_FIELDS if name not in record]
    if missing:
        raise KnowledgeError(f"missing fields {missing}")
    version = record["version"]
    if isinstance(version, bool) or not isinstance(version, int):
        raise KnowledgeError(f"version must be an integer: {version!r}")
    if not isinstance(record["sources"], list):
        raise KnowledgeError("sources must be an array")
    return KnowledgeCandidate(
        knowledge_id=str(record["knowledge_id"]),
        kind=str(record["kind"]),
        version=version,
        status=str(record["status"]),
        claim_service=record["claim_service"],
        sources=tuple(
            CandidateSource(
                str(source["run_id"]),
                parse_timestamp(str(source["incident_started_at"])),
                source["root_cause_service"],
            )
            for source in record["sources"]
        ),
    )


def read_candidates(path: Path) -> Iterator[KnowledgeCandidate]:
    with path.open(encoding="utf-8") as file:
        for number, line in enumerate(file, start=1):
            if not line.strip():
                continue
            try:
                yield parse_candidate(json.loads(line))
            except (json.JSONDecodeError, KnowledgeError, KeyError, ValueError, TypeError) as exc:
                raise KnowledgeError(f"{path}:{number}: {exc}") from exc


def write_decisions(path: Path, decisions: Iterable[ReviewDecision]) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with path.open("w", encoding="utf-8") as file:
        for decision in decisions:
            file.write(json.dumps(decision.to_record(), ensure_ascii=False) + "\n")
            count += 1
    return count
