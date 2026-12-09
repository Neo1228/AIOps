"""첫 발생 자율도 (ADR-0072, EXP-0097): 기록된 실제 알림으로 만든 구조적 사전 승인 회귀 시험.

입력 = `tests/fixtures/recorded_alerts/first_occurrence_*.json`: 실험 실행 중 저장된 감지 알림 (정답 정보 없음).
추출: `experiments/tools/lead_replay.py --fixture-run`.

| 사례 | 기록 | 기대 (운영자 선언 없는 runbook) |
| --- | --- | --- |
| first_occurrence_saturation | 풀 포화 신호(POOL_PENDING·POOL_TIMEOUT) + 오류·지연 후속 알림, usage-service 대표 | 포화 근거 있음 → 구조 조건 충족 시 첫 발생 L3 |
| first_occurrence_error_only | timeout·오류율 알림뿐(포화 신호 없음), llm-provider 대표 | 포화 근거 없음 → 구조 조건이 충족돼도 L2 |
"""

import json
from dataclasses import replace
from datetime import datetime
from pathlib import Path

from incident_intelligence.monitoring.domain.fault_correlation import AlertRef, signature_of
from incident_intelligence.remediation.adapters.runbook_catalog import DEFAULT_CATALOG, load_catalog
from incident_intelligence.remediation.domain.policy import (
    Confidence,
    Novelty,
    autonomy,
    confidence_of,
    lead_evidence,
    structural_preapproval,
)
from incident_intelligence.remediation.domain.runbook import Check, Level, Runbook

FIXTURES = Path(__file__).parent / "fixtures" / "recorded_alerts"
USAGE_SIGNATURE = "usage-service POST /v1/quota-reservations"
PROVIDER_SIGNATURE = "llm-provider POST /v1/chat/completions"


def alerts_of(name: str) -> list[AlertRef]:
    data = json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))
    return [
        AlertRef(
            a["alert_key"],
            a["signal"],
            a["service"],
            datetime.fromisoformat(a["onset"]),
            a["threshold"],
            a["root_cause"],
        )
        for a in data["alerts"]
    ]


def undeclared(name: str) -> Runbook:
    """배포 목록 runbook에서 운영자 선언만 제거 (정의 외 변경 없음). 적용 조건이 없으면 같은 형태로 추가."""
    runbook = load_catalog(DEFAULT_CATALOG).get(name)
    check = runbook.check or Check("/aiops/target/llm-gateway/llm-provider-read-timeout", differs_from="17s")
    return replace(runbook, requires_approval=None, check=check)


def test_recorded_saturation_fault_gets_first_occurrence_l3_without_operator_declaration():
    runbook = undeclared("raise-db-pool-size")
    usage = [
        a for a in alerts_of("first_occurrence_saturation") if signature_of(a.root_cause) == USAGE_SIGNATURE
    ]
    assert lead_evidence(USAGE_SIGNATURE, usage) == 2  # POOL_PENDING·POOL_TIMEOUT
    assert confidence_of(USAGE_SIGNATURE, usage) is Confidence.STRONG
    assert structural_preapproval(runbook, USAGE_SIGNATURE, usage, target_count=4) is True
    level = autonomy(
        runbook.autonomy,
        Confidence.STRONG,
        Novelty.NEW,
        False,
        requires_approval=runbook.requires_approval,
        reversible=runbook.reversible,
        blast_radius=runbook.blast_radius,
        has_history=False,
        derived_preapproval=True,
    )
    assert level is Level.L3


def test_recorded_error_only_fault_stays_at_approval_even_with_sound_runbook_structure():
    runbook = undeclared("raise-provider-timeout-chain")
    assert runbook.derives_preapproval()  # 구조는 충족: 서비스 범위·적용 조건·SSM 값 복원
    provider = [
        a
        for a in alerts_of("first_occurrence_error_only")
        if signature_of(a.root_cause) == PROVIDER_SIGNATURE
    ]
    assert provider and lead_evidence(PROVIDER_SIGNATURE, provider) == 1  # timeout·오류율 (포화 신호 없음)
    assert confidence_of(PROVIDER_SIGNATURE, provider) is Confidence.STRONG
    assert structural_preapproval(runbook, PROVIDER_SIGNATURE, provider, target_count=6) is False
    level = autonomy(
        runbook.autonomy,
        Confidence.STRONG,
        Novelty.NEW,
        False,
        requires_approval=runbook.requires_approval,
        reversible=runbook.reversible,
        blast_radius=runbook.blast_radius,
        has_history=False,
        derived_preapproval=False,
    )
    assert level is Level.L2


def test_deployed_catalog_keeps_declared_preapproval_independent_of_structure():
    """배포 목록 3종은 운영자 선언(false) 유지: 구조적 사전 승인 도입이 기존 L3 경로를 바꾸지 않음."""
    catalog = load_catalog(DEFAULT_CATALOG)
    assert [r.requires_approval for r in catalog.runbooks] == [False, False, False]
    provider = catalog.get("raise-provider-timeout-chain")
    assert (
        provider.check is None and not provider.derives_preapproval()
    )  # 구조만으로는 L3 불가, 선언으로만 L3
