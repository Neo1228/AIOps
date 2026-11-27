"""합성 정답·판정 데이터 생성 (실험 실행기 정답 형식, Phase 1 공유 계약 내보내기 형식)."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

BASE = datetime(2026, 11, 27, 10, 0, tzinfo=UTC)
PHASE_SECONDS = 20
MECHANISMS = {
    "S01": ("request.invalid-payload", "ratio"),
    "S02": ("request.low-quota-workspace", "ratio"),
    "S03": ("db.connection-hold", "connections"),
    "S06": ("provider.latency", "latency_ms"),
}
SERVICES = {"S01": "chat-api", "S02": "usage-service", "S03": "usage-service", "S06": "llm-provider"}


def iso(moment: datetime) -> str:
    return moment.isoformat(timespec="milliseconds")


def truth_document(
    run_id: str,
    scenario_id: str,
    param: float | int,
    started_at: datetime,
    *,
    status: str = "completed",
    cleanup_verified: bool = True,
) -> dict[str, Any]:
    """실행기 정답 파일 형식(필요 필드). 단계 5개 × PHASE_SECONDS, phase_started 사건 기록."""
    mechanism, name = MECHANISMS[scenario_id]
    phases = ["baseline", "inject", "hold", "remove", "recover"]
    return {
        "run_id": run_id,
        "scenario_id": scenario_id,
        "expected_root_cause": {"service": SERVICES[scenario_id], "description": "synthetic"},
        "injections": [{"mechanism": mechanism, "params": {name: param}, "ttl_seconds": 70}],
        "phases": [
            {"phase": phase, "start_offset_seconds": i * PHASE_SECONDS, "duration_seconds": PHASE_SECONDS}
            for i, phase in enumerate(phases)
        ],
        "events": [
            {
                "at": iso(started_at + timedelta(seconds=i * PHASE_SECONDS)),
                "event": "phase_started",
                "phase": p,
            }
            for i, p in enumerate(phases)
        ],
        "status": status,
        "cleanup_verified": cleanup_verified,
        "started_at": iso(started_at),
    }


def judgement(
    event_id: str,
    run_id: str,
    observed_at: datetime,
    decision: str,
    incident_id: str | None,
    *,
    repeat_of: str | None = None,
    processing_ms: float = 1.0,
    llm_tokens: int = 0,
    category: str | None = "SYSTEM_FAILURE",
    method: str = "a2",
) -> dict[str, Any]:
    return {
        "event_id": event_id,
        "run_id": run_id,
        "source": f"logs/chat-api.log:{event_id}",
        "observed_at": observed_at.isoformat().replace("+00:00", "Z"),
        "service": "chat-api",
        "error_code": "UPSTREAM_TIMEOUT",
        "category": category,
        "method": method,
        "fingerprint": "fp",
        "incident_id": incident_id,
        "decision": decision,
        "repeat_of": repeat_of,
        "processing_ms": processing_ms,
        "llm_tokens": llm_tokens,
    }


def in_window(started_at: datetime, seconds: float = 30) -> datetime:
    """inject 단계 시작(+20초) 이후 시각. 기본 30초 = inject 단계 안."""
    return started_at + timedelta(seconds=seconds)


@pytest.fixture
def dataset(tmp_path: Path) -> tuple[Path, Path]:
    """실행 6개: A(S03 학습) B(S06 학습) C(S03 학습) D(S06 평가 변형) E(S02 학습, 정책) F(S03, 해제 미확인).

    판정: B는 S03 Incident(A)에 잘못 REPEAT, C는 A에 올바른 REPEAT, D는 B에 올바른 REPEAT.
    A에는 baseline NOISE Event 1건 혼입, E는 정책 거절 2건 IGNORED + 1건 Incident 생성, C에 보류 판정 1건.
    """
    a, b, c, d, e, f = (BASE + timedelta(minutes=10 * i) for i in range(6))
    truths = [
        truth_document("r-a", "S03", 10, a),
        truth_document("r-b", "S06", 15000, b),
        truth_document("r-c", "S03", 10, c),
        truth_document("r-d", "S06", 12000, d),
        truth_document("r-e", "S02", 0.5, e),
        truth_document("r-f", "S03", 10, f, cleanup_verified=False),
    ]
    truth_dir = tmp_path / "ground-truth"
    truth_dir.mkdir()
    for document in truths:
        (truth_dir / f"{document['run_id']}.json").write_text(json.dumps(document))
    records = [
        judgement("a1", "r-a", in_window(a), "NEW", "iA", processing_ms=1),
        judgement("a2", "r-a", in_window(a, 35), "ATTACHED", "iA", processing_ms=2),
        judgement("a3", "r-a", in_window(a, 5), "ATTACHED", "iA", processing_ms=3),
        judgement("b1", "r-b", in_window(b), "REPEAT", "iB", repeat_of="iA", processing_ms=4),
        judgement("c1", "r-c", in_window(c), "REPEAT", "iC", repeat_of="iA", processing_ms=5),
        judgement("c2", "r-c", in_window(c, 40), "UNDECIDED", None, processing_ms=6),
        judgement("d1", "r-d", in_window(d), "REPEAT", "iD", repeat_of="iB", processing_ms=7),
        judgement("e1", "r-e", in_window(e), "IGNORED", None, category="POLICY_REJECTION", processing_ms=8),
        judgement(
            "e2", "r-e", in_window(e, 31), "IGNORED", None, category="POLICY_REJECTION", processing_ms=9
        ),
        judgement("e3", "r-e", in_window(e, 32), "NEW", "iE", category="POLICY_REJECTION", processing_ms=10),
        judgement("f1", "r-f", in_window(f), "NEW", "iF", processing_ms=100),
    ]
    judgements = tmp_path / "judgements.jsonl"
    judgements.write_text("".join(json.dumps(record) + "\n" for record in records))
    return judgements, truth_dir
