"""지식 검토 대역 (Phase 6): 계약 읽기, 학습 분리 출처만 정답 대조, 종류별 승인·기각 규칙, 결정 파일 계약."""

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
from aiops_evaluation.adapters.knowledge_jsonl import REQUIRED_FIELDS, parse_candidate
from aiops_evaluation.application.evaluate_investigations import OUTSIDE_FAULT_INTERVAL
from aiops_evaluation.application.review_knowledge import (
    NOT_CANDIDATE,
    OUTSIDE_TRAIN_SPLIT,
    REVIEWER,
    review_knowledge,
)
from aiops_evaluation.domain.knowledge import KnowledgeError

ROOT = Path(__file__).resolve().parents[2]
EXPORT = json.loads((ROOT / "contracts/events/knowledge-export.v1.schema.json").read_text(encoding="utf-8"))
REVIEW = json.loads((ROOT / "contracts/events/knowledge-review.v1.schema.json").read_text(encoding="utf-8"))
INJECT_AT = BASE + timedelta(seconds=PHASE_SECONDS)


def candidate(
    number: int,
    kind: str = "EPISODE",
    claim: str | None = "usage-service",
    sources: list[tuple[str, str | None]] | None = None,
    status: str = "CANDIDATE",
    started_offset: float = 5,
) -> dict[str, Any]:
    example = EXPORT["examples"][0]
    record = dict(example)
    record.update(
        {
            "knowledge_id": f"00000000-0000-4000-8000-{number:012d}",
            "kind": kind,
            "status": status,
            "claim_service": None if kind == "STRATEGY" else claim,
            "sources": [
                {
                    **example["sources"][0],
                    "run_id": run_id,
                    "incident_started_at": (INJECT_AT + timedelta(seconds=started_offset)).isoformat(),
                    "root_cause_service": service,
                }
                for run_id, service in (sources or [("r-pool", "usage-service")])
            ],
        }
    )
    return record


def truths() -> dict[str, Any]:
    documents = [
        truth_document("r-pool", "S03", 10, BASE),  # train
        truth_document("r-llm", "S06", 15000, BASE),  # train
        truth_document("r-eval", "S03", 8, BASE),  # eval
    ]
    return {doc["run_id"]: parse_run_truth(doc) for doc in documents}


def test_contract_example_parses_and_required_fields_match() -> None:
    parsed = parse_candidate(EXPORT["examples"][0])

    assert parsed.kind == "STRATEGY" and parsed.claim_service is None and len(parsed.sources) == 1
    assert set(REQUIRED_FIELDS) <= set(EXPORT["required"])
    with pytest.raises(KnowledgeError, match="claim_service"):
        parse_candidate({**candidate(1), "claim_service": None})
    with pytest.raises(KnowledgeError, match="missing"):
        parse_candidate({"knowledge_id": "x"})


def test_reviewer_approves_correct_sources_and_true_refutations_only_on_train() -> None:
    records = [
        candidate(1),  # 과거 원인 = 정답 → 승인
        candidate(
            2, sources=[("r-pool", "usage-service"), ("r-llm", "usage-service")]
        ),  # 한 출처 오답 → 기각
        candidate(3, kind="STRATEGY", sources=[("r-llm", "llm-provider")]),  # 정답 출처 전략 → 승인
        candidate(4, kind="REFUTATION", claim="agent-orchestrator"),  # 원인 아님 → 승인
        candidate(5, kind="REFUTATION", claim="usage-service"),  # 정답 원인을 기각 → 기각
        candidate(6, sources=[("r-eval", "usage-service")]),  # eval 실행 → 검토 안 함
        candidate(7, sources=[("r-unknown", "usage-service")]),
        candidate(8, started_offset=-10),
        candidate(9, status="APPROVED"),
    ]

    report = review_knowledge([parse_candidate(r) for r in records], truths())

    outcomes = {d.knowledge_id[-1]: (d.outcome, d.reason) for d in report.decisions}
    assert outcomes == {
        "1": ("APPROVED", "source_cause_correct"),
        "2": ("REJECTED", "source_cause_incorrect"),
        "3": ("APPROVED", "source_cause_correct"),
        "4": ("APPROVED", "refuted_service_not_cause"),
        "5": ("REJECTED", "refuted_service_is_cause"),
    }
    assert report.approved == {"EPISODE": 1, "REFUTATION": 1, "STRATEGY": 1}
    assert report.rejected == {"EPISODE": 1, "REFUTATION": 1}
    assert report.unreviewed == {
        "no ground truth": 1,
        NOT_CANDIDATE: 1,
        OUTSIDE_FAULT_INTERVAL: 1,
        OUTSIDE_TRAIN_SPLIT: 1,
    }
    assert all(d.reviewer == REVIEWER for d in report.decisions)


def test_cli_writes_decision_file_matching_review_contract(tmp_path: Path, capsys) -> None:
    truth_dir = tmp_path / "ground-truth"
    truth_dir.mkdir()
    (truth_dir / "r-pool.json").write_text(json.dumps(truth_document("r-pool", "S03", 10, BASE)))
    path = tmp_path / "knowledge.jsonl"
    path.write_text("\n".join(json.dumps(r) for r in [candidate(1), candidate(5, kind="REFUTATION")]) + "\n")
    out = tmp_path / "decisions.jsonl"

    code = cli.main(
        [
            "--knowledge-candidates",
            str(path),
            "--decisions-out",
            str(out),
            "--ground-truth-dir",
            str(truth_dir),
        ]
    )

    report = json.loads(capsys.readouterr().out)
    lines = [json.loads(line) for line in out.read_text().splitlines()]
    assert code == 0 and report["approved"] == {"EPISODE": 1} and report["rejected"] == {"REFUTATION": 1}
    assert [line["outcome"] for line in lines] == ["APPROVED", "REJECTED"]
    assert all(schema_errors(line, REVIEW) == [] for line in lines)
    assert list(lines[0]) == list(REVIEW["properties"])
    # 결정 파일에는 정답 원인·실행 조건 미포함 (결정·사유만)
    assert "usage-service" not in out.read_text()


def test_cli_requires_decisions_out_with_candidates(tmp_path: Path, capsys) -> None:
    path = tmp_path / "knowledge.jsonl"
    path.write_text("")

    assert cli.main(["--knowledge-candidates", str(path), "--ground-truth-dir", str(tmp_path)]) == 2
    assert "--decisions-out" in capsys.readouterr().err
