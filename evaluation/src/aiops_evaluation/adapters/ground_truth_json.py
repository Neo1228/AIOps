"""정답 파일 읽기: evaluation/ground-truth/<run_id>.json (실험 실행기 기록 형식, docs/guides/experiments.md)."""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from aiops_evaluation.adapters.judgements_jsonl import parse_timestamp
from aiops_evaluation.domain.ground_truth import GroundTruthError, InjectionCondition, RunTruth


def _phase_started_at(document: dict[str, Any], phase: str, started_at: datetime) -> datetime:
    """실행기 기록 `phase_started` 시각. 기록이 없으면(중단 실행) 계획 시각 = 시작 + 단계 오프셋."""
    for event in document.get("events", []):
        if event.get("event") == "phase_started" and event.get("phase") == phase:
            return parse_timestamp(event["at"])
    for planned in document["phases"]:
        if planned["phase"] == phase:
            return started_at + timedelta(seconds=float(planned["start_offset_seconds"]))
    raise GroundTruthError(f"phase {phase} missing")


def parse_run_truth(document: dict[str, Any]) -> RunTruth:
    started_at = parse_timestamp(document["started_at"])
    return RunTruth(
        run_id=str(document["run_id"]),
        scenario_id=str(document["scenario_id"]),
        root_cause_service=str(document["expected_root_cause"]["service"]),
        injections=tuple(
            InjectionCondition(str(item["mechanism"]), dict(item.get("params", {})))
            for item in document["injections"]
        ),
        started_at=started_at,
        inject_started_at=_phase_started_at(document, "inject", started_at),
        remove_started_at=_phase_started_at(document, "remove", started_at),
        status=str(document.get("status")),
        cleanup_verified=document.get("cleanup_verified") is True,
    )


def read_ground_truth_dir(directory: Path) -> tuple[dict[str, RunTruth], dict[str, str]]:
    """디렉터리의 정답 파일 전부 → (정답, 채점 불가 실행과 사유). 시작 시각 없는 파일 = 설정 단계 실패 실행."""
    truths: dict[str, RunTruth] = {}
    unusable: dict[str, str] = {}
    for path in sorted(directory.glob("*.json")):
        try:
            document = json.loads(path.read_text(encoding="utf-8"))
            if "started_at" not in document:
                unusable[str(document["run_id"])] = f"status={document.get('status')} (not started)"
                continue
            truths[str(document["run_id"])] = parse_run_truth(document)
        except (KeyError, TypeError, ValueError) as exc:
            raise GroundTruthError(f"{path}: {exc!r}") from exc
    return truths, unusable
