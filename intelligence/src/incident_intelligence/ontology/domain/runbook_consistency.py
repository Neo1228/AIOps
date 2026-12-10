"""runbook ↔ 온톨로지 정합: 조치가 원인 서비스·신호와 맞는 자원을 바꾸는지 정적으로 검사 (ADR-0078).

runbook 정의(`remediation.domain.runbook`)는 서비스·신호·파라미터를 각각 문자열로 적는다. 이 검사는 그 문자열 사이의
메커니즘 연결을 온톨로지로 확인:

| # | 규칙 | 근거 관계 |
| --- | --- | --- |
| 1 | `service`가 서비스 개체 | Service |
| 2 | `signals` 전부 감지 신호 | DetectionSignal |
| 3 | 참조 파라미터 전부 온톨로지에 존재 | Parameter |
| 4 | 파라미터가 정하는 자원이 원인 서비스의 자원이거나, 원인 서비스로 향하는 호출 경로(`mediates` → `depends_on` 폐포)의 시간 한도 | configures, used_by, mediates, depends_on |
| 5 | `signals` 전부를 그 자원의 고장 양상이 드러냄 | exhibits, manifests_as |
| 6 | 조치(값 지정) 파라미터는 실행 중 반영(`runtime`): 확인 시간 안에 효과 관측 가능 | takes_effect |
| 7 | 사용하는 변경 경로를 그 고장 양상의 조치 종류가 지원 | changed_by, mitigated_by, applied_through |
"""

from collections.abc import Iterable
from dataclasses import dataclass

from incident_intelligence.ontology.domain.model import Ontology
from incident_intelligence.ontology.domain.topology import downstream_services, has_service, service_id

SSM_CHANNEL = "ssm-parameter"


@dataclass(frozen=True)
class RunbookClaim:
    """runbook 1건이 주장하는 서비스·신호·파라미터 (정의 파일의 값, 온톨로지 의존 없음)."""

    name: str
    service: str
    signals: frozenset[str]
    action_parameters: tuple[str, ...]
    other_parameters: tuple[str, ...] = ()
    channels: frozenset[str] = frozenset()


def _parameter_id(path: str) -> str:
    return f"parameter:{path}"


def _resource_serves(ontology: Ontology, resource: str, service: str) -> bool:
    if service_id(service) in ontology.related(resource, "used_by"):
        return True
    for target in ontology.related(resource, "mediates"):
        name = target.split(":", 1)[1]
        if name == service or service in downstream_services(ontology, name):
            return True
    return False


def check_runbook(ontology: Ontology, claim: RunbookClaim) -> tuple[str, ...]:
    """위반 목록 (정합하면 빈 튜플)."""
    findings: list[str] = []

    def found(message: str) -> None:
        findings.append(f"{claim.name}: {message}")

    if not has_service(ontology, claim.service):
        found(f"서비스 {claim.service}가 온톨로지에 없음")
    for signal in sorted(claim.signals):
        if not ontology.is_a(f"signal:{signal}", "DetectionSignal"):
            found(f"신호 {signal}가 감지 신호 아님")
    resources: set[str] = set()
    known: list[str] = []
    for path in (*claim.action_parameters, *claim.other_parameters):
        ident = _parameter_id(path)
        if not ontology.is_a(ident, "Parameter"):
            found(f"파라미터 {path}가 온톨로지에 없음")
            continue
        known.append(ident)
        configured = ontology.related(ident, "configures")
        if has_service(ontology, claim.service) and not any(
            _resource_serves(ontology, resource, claim.service) for resource in configured
        ):
            found(f"파라미터 {path}가 정하는 자원이 서비스 {claim.service}의 자원도 호출 경로 한도도 아님")
        resources.update(configured)
    for path in claim.action_parameters:
        ident = _parameter_id(path)
        if ontology.is_a(ident, "Parameter") and ontology.attribute(ident, "takes_effect") != "runtime":
            found(f"파라미터 {path}는 재기동 후 반영: 실행 중 조치·확인 불가")
    modes = {mode for resource in resources for mode in ontology.related(resource, "exhibits")}
    if known:
        manifested = {signal for mode in modes for signal in ontology.related(mode, "manifests_as")}
        for signal in sorted(claim.signals):
            if f"signal:{signal}" not in manifested:
                found(f"신호 {signal}를 드러내는 고장 양상이 파라미터 자원에 없음")
    for channel in sorted(claim.channels):
        channel_id = f"change-channel:{channel}"
        if not ontology.is_a(channel_id, "ChangeChannel"):
            found(f"변경 경로 {channel}가 온톨로지에 없음")
            continue
        for ident in known:
            if channel_id not in ontology.related(ident, "changed_by"):
                found(f"파라미터 {ident.split(':', 1)[1]}는 변경 경로 {channel}로 바꾸지 않음")
        remedies = {remedy for mode in modes for remedy in ontology.related(mode, "mitigated_by")}
        if modes and not any(
            channel_id in ontology.related(remedy, "applied_through") for remedy in remedies
        ):
            found(f"변경 경로 {channel}로 적용하는 조치 종류가 그 고장 양상의 완화책에 없음")
    return tuple(findings)


def check_runbooks(ontology: Ontology, claims: Iterable[RunbookClaim]) -> tuple[str, ...]:
    return tuple(finding for claim in claims for finding in check_runbook(ontology, claim))
