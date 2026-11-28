"""정답 파일 읽기: evaluation/ground-truth/<run_id>.json (실험 실행기 기록 형식, docs/guides/experiments.md)."""

from __future__ import annotations

import json
import tomllib
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from aiops_evaluation.adapters.timestamps import parse_timestamp
from aiops_evaluation.domain.ground_truth import (
    CONFIG_CHANGE_MECHANISM,
    DEFAULT_LABEL_GRACE_SECONDS,
    CausalChange,
    GroundTruthError,
    InjectionCondition,
    RunTruth,
)

# 실행기 기록: 부하 생성기 응답 대기 상한(초). 정답 구간 유예의 근거 (docs/guides/evaluation.md §2)
CLIENT_TIMEOUT_FIELD = "client_timeout_seconds"


def _phase_started_at(document: dict[str, Any], phase: str, started_at: datetime) -> datetime:
    """실행기 기록 `phase_started` 시각. 기록이 없으면(중단 실행) 계획 시각 = 시작 + 단계 오프셋."""
    for event in document.get("events", []):
        if event.get("event") == "phase_started" and event.get("phase") == phase:
            return parse_timestamp(event["at"])
    for planned in document["phases"]:
        if planned["phase"] == phase:
            return started_at + timedelta(seconds=float(planned["start_offset_seconds"]))
    raise GroundTruthError(f"phase {phase} missing")


def _causal_change(document: dict[str, Any]) -> CausalChange | None:
    """설정 변경 주입의 적용 응답(`injection_applied`, 실행기 기록). 적용 전 중단·설정 변경 주입 없음 = None."""
    for event in document.get("events", []):
        if event.get("event") == "injection_applied" and event.get("mechanism") == CONFIG_CHANGE_MECHANISM:
            response = event["response"]
            version = response.get("version")
            return CausalChange(
                key=str(response["name"]),
                version=int(version) if version else None,
                changed_at=parse_timestamp(str(response.get("changed_at") or event["at"])),
            )
    return None


def _decoys(document: dict[str, Any]) -> tuple[InjectionCondition, ...]:
    """무관 변경 조건: 파라미터 + 적용 시각 구간(inject 시작 기준). 시드로 정해지는 실제 시각은 조건 키 제외."""
    return tuple(
        InjectionCondition(
            str(item["mechanism"]),
            {
                **item.get("params", {}),
                "offset_min_seconds": float(item["offset_min_seconds"]),
                "offset_max_seconds": float(item["offset_max_seconds"]),
            },
        )
        for item in document.get("decoys", [])
    )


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
        preconditions=tuple(
            InjectionCondition(str(item["mechanism"]), dict(item.get("params", {})))
            for item in document.get("preconditions", [])
        ),
        label_grace_seconds=float(
            document.get("load", {}).get(CLIENT_TIMEOUT_FIELD, DEFAULT_LABEL_GRACE_SECONDS)
        ),
        decoys=_decoys(document),
        causal_change=_causal_change(document),
    )


INVALIDATED_RUNS_FILE = "invalidated-runs.toml"


def read_invalidated_runs(path: Path) -> dict[str, str]:
    """사후 무효 판정 실행 목록(git 추적). 정답 파일이 정상이어도 실험 조건 오염 실행 제외. 파일 부재 = 0건."""
    if not path.exists():
        return {}
    try:
        document = tomllib.loads(path.read_text(encoding="utf-8"))
        return {str(item["run_id"]): f"invalidated: {item['reason']}" for item in document.get("runs", [])}
    except (KeyError, TypeError, tomllib.TOMLDecodeError) as exc:
        raise GroundTruthError(f"{path}: {exc!r}") from exc


def read_ground_truth_dir(
    directory: Path, invalidated: dict[str, str] | None = None
) -> tuple[dict[str, RunTruth], dict[str, str]]:
    """디렉터리의 정답 파일 전부 → (정답, 채점 불가 실행과 사유). 시작 시각 없는 파일 = 설정 단계 실패 실행.

    invalidated: 사후 무효 실행(run_id → 사유). 정답에서 빼고 채점 불가 사유로 기록.
    """
    truths: dict[str, RunTruth] = {}
    unusable: dict[str, str] = dict(invalidated or {})
    for path in sorted(directory.glob("*.json")):
        try:
            document = json.loads(path.read_text(encoding="utf-8"))
            run_id = str(document["run_id"])
            if run_id in unusable:
                continue
            if "started_at" not in document:
                unusable[run_id] = f"status={document.get('status')} (not started)"
                continue
            truths[run_id] = parse_run_truth(document)
        except (KeyError, TypeError, ValueError) as exc:
            raise GroundTruthError(f"{path}: {exc!r}") from exc
    return truths, unusable
