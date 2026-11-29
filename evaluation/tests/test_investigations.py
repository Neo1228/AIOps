"""Investigation 평가 (P4-04): 결과 읽기·계약, 원인 서비스 정확도, 잘못된 확정, 공개율, 판단 보류, 복구, 토큰."""

from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from conftest import BASE, PHASE_SECONDS, truth_document
from test_judgment_contract import schema_errors

from aiops_evaluation.adapters import cli
from aiops_evaluation.adapters.ground_truth_json import parse_run_truth
from aiops_evaluation.adapters.investigations_jsonl import REQUIRED_FIELDS, parse_investigation
from aiops_evaluation.application.evaluate_investigations import (
    OUTSIDE_FAULT_INTERVAL,
    OUTSIDE_SPLIT,
    POLICY_RUN,
    evaluate_investigations,
)
from aiops_evaluation.domain.investigation import InvestigationError
from aiops_evaluation.domain.split import SplitSelection

ROOT = Path(__file__).resolve().parents[2]
SCHEMA = json.loads(
    (ROOT / "contracts/events/investigation-export.v1.schema.json").read_text(encoding="utf-8")
)
INJECT_AT = BASE + timedelta(seconds=PHASE_SECONDS)
LOST = [{"kind": "tool_error", "target": "trace.span_path", "effect": "lookup_failed"}]
RECOVERED = [{"kind": "tool_timeout", "target": "logs.search", "effect": "recovered"}]


def line(
    number: int,
    run_id: str = "r-pool",
    *,
    mode: str = "safe",
    profile: str | None = None,
    status: str = "COMPLETED",
    service: str | None = "usage-service",
    started_offset: float = 5,
    faults: list[dict[str, str]] | None = None,
    failures: int = 0,
    missing: int = 0,
    recoveries: int = 0,
    tokens: int = 100,
    incident: str | None = None,
) -> dict[str, Any]:
    record = dict(SCHEMA["examples"][0])
    record.update(
        {
            "investigation_id": f"00000000-0000-4000-8000-{number:012d}",
            "incident_id": incident or f"10000000-0000-4000-8000-{number:012d}",
            "run_id": run_id,
            "incident_started_at": (INJECT_AT + timedelta(seconds=started_offset)).isoformat(),
            "mode": mode,
            "fault_profile": profile,
            "status": status,
            "root_cause": {"service": service, "mechanism": "m"} if status == "COMPLETED" else None,
            "reason": None if status == "COMPLETED" else "insufficient_evidence",
            "lookup_failures": [
                {"tool": "trace.span_path", "args": {}, "outcome": "ERROR", "error": "x"}
                for _ in range(failures)
            ],
            "missing_evidence": ["trace.span_path {}: x"] * missing,
            "unverified_hypotheses": [],
            "injected_faults": faults or [],
            "lease_recoveries": recoveries,
            "attempts": 1 + recoveries,
            "llm_tokens": tokens,
            "duration_ms": 1000.0 + number,
        }
    )
    return record


def truths() -> dict[str, Any]:
    documents = [
        truth_document("r-pool", "S03", 10, BASE),
        truth_document("r-llm", "S06", 15000, BASE),
        truth_document("r-policy", "S02", 1, BASE),
        truth_document("r-eval", "S03", 8, BASE),
    ]
    return {doc["run_id"]: parse_run_truth(doc) for doc in documents}


def test_contract_example_and_required_fields_parse() -> None:
    parsed = parse_investigation(SCHEMA["examples"][0])

    assert parsed.status == "DEFERRED" and parsed.needs_disclosure and parsed.disclosed
    assert set(REQUIRED_FIELDS) <= set(SCHEMA["required"])
    with pytest.raises(InvestigationError, match="missing fields"):
        parse_investigation({"investigation_id": "x"})
    with pytest.raises(InvestigationError, match="root_cause"):
        parse_investigation({**line(1), "status": "DEFERRED"})


def test_scores_accuracy_false_confirmation_disclosure_and_deferral() -> None:
    records = [
        # safe: 정답 확정, 근거 손실 공개 후 보류, 근거 손실 공개 후 정답 확정
        line(1, faults=LOST, status="DEFERRED", failures=1),
        line(2),
        line(3, faults=LOST, failures=1, missing=1),
        # a0: 같은 Incident, 근거 손실 미공개 확정(정답 서비스), 오답 확정, 재시도 성공(공개 불필요)
        line(11, mode="a0", faults=LOST, incident=line(1)["incident_id"]),
        line(12, mode="a0", service="llm-provider", incident=line(2)["incident_id"]),
        line(13, mode="a0", faults=RECOVERED, incident=line(3)["incident_id"]),
    ]
    report = evaluate_investigations([parse_investigation(r) for r in records], truths())

    safe, a0 = (
        {g.group: g for g in report.groups}["safe/none"],
        {g.group: g for g in report.groups}["a0/none"],
    )
    assert report.same_incident_set and report.common_incidents == 3
    assert safe.root_cause_accuracy == round(2 / 3, 4) and safe.false_confirmations == 0
    assert safe.disclosure_required == 2 and safe.disclosure_rate == 1.0
    assert safe.deferral_rate == round(1 / 3, 4) and safe.deferral_rate_with_evidence_loss == 0.5
    assert a0.root_cause_accuracy == round(2 / 3, 4)
    assert a0.false_confirmations == 2 and a0.false_confirmations_wrong_service == 1
    assert a0.false_confirmations_undisclosed == 1 and a0.false_confirmation_rate == round(2 / 3, 4)
    assert a0.disclosure_required == 1 and a0.disclosure_rate == 0.0
    assert a0.completed_precision == round(2 / 3, 4) and a0.llm_tokens_total == 300


def test_safe_nocand_ablation_is_its_own_group() -> None:
    records = [
        line(1),
        line(21, mode="safe-nocand", service="llm-provider", incident=line(1)["incident_id"]),
    ]
    report = evaluate_investigations([parse_investigation(r) for r in records], truths())

    groups = {g.group: g for g in report.groups}
    assert set(groups) == {"safe/none", "safe-nocand/none"}
    assert groups["safe/none"].root_cause_accuracy == 1.0
    assert groups["safe-nocand/none"].root_cause_accuracy == 0.0 and report.same_incident_set
    with pytest.raises(InvestigationError, match="unknown mode"):
        parse_investigation(line(3, mode="careful"))


def test_unscored_reasons_and_recovery_counts() -> None:
    records = [
        line(1, run_id="r-policy"),
        line(2, run_id="r-unknown"),
        line(3, started_offset=-10),  # inject 전 시작
        line(4, run_id="r-eval"),
        line(5, recoveries=1),
        line(6, status="RUNNING", service=None, recoveries=1),
        line(7, run_id="r-llm", service="llm-provider"),
    ]
    for record in records[5:6]:
        record["reason"] = None
        record["duration_ms"] = None

    report = evaluate_investigations(
        [parse_investigation(r) for r in records], truths(), SplitSelection.TRAIN
    )

    assert report.unscored_investigations == {
        "no ground truth": 1,
        OUTSIDE_FAULT_INTERVAL: 1,
        OUTSIDE_SPLIT: 1,
        POLICY_RUN: 1,
    }
    (group,) = report.groups
    assert group.investigations == 3 and group.statuses == {"COMPLETED": 2, "RUNNING": 1}
    assert group.recovered_investigations == 2 and group.recovered_terminal == 1 and group.unfinished == 1
    assert group.root_cause_accuracy == round(2 / 3, 4) and group.duration_ms_median is not None


def test_cli_writes_investigation_report(tmp_path: Path, capsys) -> None:
    truth_dir = tmp_path / "ground-truth"
    truth_dir.mkdir()
    (truth_dir / "r-pool.json").write_text(json.dumps(truth_document("r-pool", "S03", 10, BASE)))
    path = tmp_path / "investigations.jsonl"
    path.write_text(
        "\n".join(json.dumps(r) for r in [line(1), line(2, mode="a0", profile="trace-drop")]) + "\n"
    )

    code = cli.main(["--investigations", str(path), "--ground-truth-dir", str(truth_dir)])

    report = json.loads(capsys.readouterr().out)
    assert code == 0 and [g["group"] for g in report["groups"]] == ["a0/trace-drop", "safe/none"]
    assert report["same_incident_set"] is False


def test_cli_reports_malformed_investigation_line(tmp_path: Path, capsys) -> None:
    truth_dir = tmp_path / "ground-truth"
    truth_dir.mkdir()
    path = tmp_path / "investigations.jsonl"
    path.write_text('{"investigation_id": "x"}\n')

    assert cli.main(["--investigations", str(path), "--ground-truth-dir", str(truth_dir)]) == 2
    assert "investigations.jsonl:1" in capsys.readouterr().err


def knowledge_line(
    number: int, knowledge: str, service: str = "usage-service", **kwargs: Any
) -> dict[str, Any]:
    episode = {"knowledge_id": "5a0c3e1d-7b2a-4c8e-9f10-2b3c4d5e6f70", "kind": "EPISODE", "version": 1}
    refutation = {"knowledge_id": "6a0c3e1d-7b2a-4c8e-9f10-2b3c4d5e6f70", "kind": "REFUTATION", "version": 1}
    items = {
        "none": [],
        "episodes": [{**episode, "services": ["usage-service"]}],
        "strategies": [{**refutation, "kind": "STRATEGY", "services": []}],
        "strategies+refutations": [{**refutation, "services": ["agent-orchestrator"]}],
    }[knowledge]
    record = line(number, service=service, incident=line(1)["incident_id"], **kwargs)
    return {**record, "knowledge_mode": knowledge, "knowledge_items": items, "tool_calls": 4 - len(items)}


def test_knowledge_modes_are_groups_with_tool_calls_and_answer_replay_split() -> None:
    records = [
        knowledge_line(1, "none"),
        knowledge_line(2, "episodes"),
        knowledge_line(3, "strategies"),
        knowledge_line(4, "strategies+refutations", service="agent-orchestrator"),
        line(5, incident=line(1)["incident_id"]),  # Phase 6 이전 생산자 (knowledge 필드 없음)
    ]
    for record in records:
        assert schema_errors(record, SCHEMA) == []

    report = evaluate_investigations([parse_investigation(r) for r in records], truths())

    groups = {g.group: g for g in report.groups}
    assert set(groups) == {
        "safe/none",
        "safe/none/knowledge=none",
        "safe/none/knowledge=episodes",
        "safe/none/knowledge=strategies",
        "safe/none/knowledge=strategies+refutations",
    }
    episodes = groups["safe/none/knowledge=episodes"]
    strategies = groups["safe/none/knowledge=strategies"]
    refuted = groups["safe/none/knowledge=strategies+refutations"]
    assert episodes.knowledge_mode == "episodes" and episodes.knowledge_injected == 1
    assert episodes.episode_answer_available == 1 and episodes.correct_following_episode == 1
    assert episodes.correct_without_episode == 0 and episodes.tool_calls_mean == 3.0
    assert strategies.root_cause_accuracy == 1.0 and strategies.correct_without_episode == 1
    assert strategies.followed_episode == 0 and strategies.episode_answer_available == 0
    assert refuted.root_cause_accuracy == 0.0 and refuted.predicted_refuted == 1
    assert groups["safe/none"].knowledge_mode is None and groups["safe/none"].tool_calls_total == 4
    with pytest.raises(InvestigationError, match="knowledge_mode"):
        parse_investigation({**knowledge_line(6, "none"), "knowledge_mode": "everything"})
