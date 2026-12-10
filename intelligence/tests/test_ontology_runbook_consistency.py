"""runbook ↔ 온톨로지 정합: 저장소 runbook은 통과, 어긋난 정의는 규칙별로 검출 (ADR-0078, EXP-0104)."""

from dataclasses import replace
from pathlib import Path

import pytest

from incident_intelligence.ontology.domain.runbook_consistency import RunbookClaim, check_runbook
from incident_intelligence.ontology.domain.standard import standard_ontology
from incident_intelligence.remediation.adapters.runbook_catalog import (
    DEFAULT_CATALOG,
    load_catalog,
    ontology_findings,
    runbook_claims,
)

POOL = "/aiops/target/usage-service/db-max-pool-size"
GATEWAY_TIMEOUT = "/aiops/target/llm-gateway/llm-provider-read-timeout"
ORCHESTRATOR_TIMEOUT = "/aiops/target/agent-orchestrator/llm-gateway-read-timeout"
RUNBOOK_FILES = sorted((Path(DEFAULT_CATALOG).parent).glob("*.toml"))

POOL_CLAIM = RunbookClaim(
    "pool",
    "usage-service",
    frozenset({"POOL_PENDING", "POOL_TIMEOUT"}),
    (POOL,),
    channels=frozenset({"ssm-parameter"}),
)
CHAIN_CLAIM = RunbookClaim(
    "chain",
    "llm-provider",
    frozenset({"TIMEOUT", "ERROR_RATIO"}),
    (GATEWAY_TIMEOUT, ORCHESTRATOR_TIMEOUT),
    channels=frozenset({"ssm-parameter"}),
)


def findings(claim: RunbookClaim) -> str:
    return "\n".join(check_runbook(standard_ontology(), claim))


@pytest.mark.parametrize("path", RUNBOOK_FILES, ids=lambda path: path.name)
def test_repository_runbooks_are_consistent_with_ontology(path):
    assert ontology_findings(load_catalog(path), standard_ontology()) == ()


def test_runbook_claims_split_action_condition_and_rollback_parameters():
    claims = {claim.name: claim for claim in runbook_claims(load_catalog(DEFAULT_CATALOG))}
    restore = claims["restore-db-pool-size"]
    assert restore.action_parameters == (POOL,)
    assert restore.other_parameters == ()  # check·rollback은 같은 파라미터
    assert claims["raise-provider-timeout-chain"].action_parameters == (GATEWAY_TIMEOUT, ORCHESTRATOR_TIMEOUT)
    assert all(claim.channels == {"ssm-parameter"} for claim in claims.values())


def test_pool_and_timeout_chain_claims_pass():
    assert findings(POOL_CLAIM) == ""
    assert findings(CHAIN_CLAIM) == ""


def test_reject_when_service_is_not_in_ontology():
    assert "서비스 billing-service가 온톨로지에 없음" in findings(
        replace(POOL_CLAIM, service="billing-service")
    )


def test_reject_when_signal_is_not_a_detection_signal():
    assert "신호 POOL_SATURATION가 감지 신호 아님" in findings(
        replace(POOL_CLAIM, signals=frozenset({"POOL_SATURATION"}))
    )
    assert "신호 NOT_A_SIGNAL가 감지 신호 아님" in findings(
        replace(POOL_CLAIM, signals=frozenset({"NOT_A_SIGNAL"}))
    )


def test_reject_when_parameter_is_unknown():
    assert "파라미터 /aiops/target/usage-service/unknown-key가 온톨로지에 없음" in findings(
        replace(POOL_CLAIM, action_parameters=("/aiops/target/usage-service/unknown-key",))
    )


def test_reject_when_parameter_resource_is_unrelated_to_root_service():
    message = findings(replace(POOL_CLAIM, service="llm-gateway"))
    assert f"파라미터 {POOL}가 정하는 자원이 서비스 llm-gateway의 자원도 호출 경로 한도도 아님" in message


def test_reject_when_timeout_chain_targets_service_off_the_call_path():
    message = findings(replace(CHAIN_CLAIM, service="usage-service"))
    assert f"파라미터 {GATEWAY_TIMEOUT}가 정하는 자원이" in message


def test_accept_timeout_chain_for_services_downstream_of_the_limited_call():
    assert findings(replace(CHAIN_CLAIM, service="llm-provider")) == ""
    assert (
        findings(replace(CHAIN_CLAIM, service="llm-gateway", action_parameters=(ORCHESTRATOR_TIMEOUT,))) == ""
    )


def test_reject_when_signal_is_not_manifested_by_parameter_resource():
    message = findings(replace(POOL_CLAIM, signals=frozenset({"POOL_PENDING", "TIMEOUT"})))
    assert "신호 TIMEOUT를 드러내는 고장 양상이 파라미터 자원에 없음" in message
    assert "POOL_PENDING를 드러내는" not in message


def test_reject_when_action_parameter_needs_restart():
    restart = "/aiops/target/usage-service/reservation-ttl"
    assert f"파라미터 {restart}는 재기동 후 반영" in findings(
        replace(POOL_CLAIM, action_parameters=(restart,))
    )


def test_condition_parameter_may_need_restart_when_only_read():
    claim = replace(POOL_CLAIM, other_parameters=("/aiops/target/usage-service/reservation-ttl",))
    assert "재기동 후 반영" not in findings(claim)


def test_reject_when_change_channel_is_unknown_or_unsupported():
    assert "변경 경로 kubectl가 온톨로지에 없음" in findings(
        replace(POOL_CLAIM, channels=frozenset({"kubectl"}))
    )
    message = findings(replace(POOL_CLAIM, channels=frozenset({"image-tag"})))
    assert "파라미터" in message and "변경 경로 image-tag로 바꾸지 않음" in message
    assert "변경 경로 image-tag로 적용하는 조치 종류가 그 고장 양상의 완화책에 없음" in message


def test_ontology_findings_report_when_catalog_targets_wrong_service():
    import tomllib

    from incident_intelligence.remediation.adapters.runbook_catalog import parse_catalog

    document = tomllib.loads(DEFAULT_CATALOG.read_text(encoding="utf-8"))
    document["runbook"][0]["service"] = "llm-gateway"
    catalog = parse_catalog(document)
    found = ontology_findings(catalog, standard_ontology())
    assert found and all(item.startswith("restore-db-pool-size: ") for item in found)
