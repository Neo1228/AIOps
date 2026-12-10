"""runbook 목록 TOML 읽기 (`intelligence/runbooks/*.toml`). 형식: 파일 머리 주석 참고."""

import tomllib
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from incident_intelligence.ontology.domain.model import Ontology
from incident_intelligence.ontology.domain.runbook_consistency import RunbookClaim, check_runbooks
from incident_intelligence.remediation.domain.runbook import Catalog, Check, Level, Runbook, Step, StepKind

SSM_ENDPOINT = "ssm"
DEFAULT_CATALOG = Path(__file__).resolve().parents[4] / "runbooks" / "testbed.toml"


def _steps(raw: Any) -> tuple[Step, ...]:
    if raw is None:
        return ()
    items = raw if isinstance(raw, list) else [raw]
    return tuple(step for item in items if (step := _step(item)) is not None)


def _step(raw: Mapping[str, Any] | None) -> Step | None:
    if raw is None:
        return None
    return Step(
        kind=StepKind(raw["kind"]),
        endpoint=raw.get("endpoint"),
        method=raw.get("method"),
        path=raw.get("path"),
        parameter=raw.get("parameter"),
        value=None if raw.get("value") is None else str(raw["value"]),
    )


def _check(raw: Mapping[str, Any]) -> Check:
    return Check(
        parameter=raw["parameter"],
        differs_from=None if raw.get("differs_from") is None else str(raw["differs_from"]),
        below=None if raw.get("below") is None else str(raw["below"]),
    )


def parse_catalog(document: Mapping[str, Any]) -> Catalog:
    runbooks = []
    for raw in document.get("runbook", []):
        actions = _steps(raw.get("actions", raw.get("action")))
        check = raw.get("check")
        runbooks.append(
            Runbook(
                name=raw["name"],
                description=raw.get("description", ""),
                service=raw["service"],
                signals=frozenset(raw["signals"]),
                actions=actions,
                autonomy=Level.parse(raw["autonomy"]),
                blast_radius=raw["blast_radius"],
                reversible=bool(raw["reversible"]),
                verify_seconds=float(raw["verify_seconds"]),
                rollback=_steps(raw.get("rollbacks", raw.get("rollback"))) or None,
                check=_check(check) if check else None,
                requires_approval=None if "requires_approval" not in raw else bool(raw["requires_approval"]),
                verify_signals=frozenset(raw.get("verify_signals", [])),
            )
        )
    endpoints = {str(name): str(url) for name, url in document.get("endpoints", {}).items()}
    catalog = Catalog(tuple(runbooks), endpoints)
    uses_ssm = any(
        step is not None and step.kind is not StepKind.HTTP
        for runbook in catalog.runbooks
        for step in (*runbook.actions, *(runbook.rollback or ()))
    ) or any(runbook.check for runbook in catalog.runbooks)
    if uses_ssm and SSM_ENDPOINT not in endpoints:
        raise ValueError("SSM 단계·적용 조건 사용 시 [endpoints] ssm 필수")
    return catalog


def load_catalog(path: Path = DEFAULT_CATALOG) -> Catalog:
    with path.open("rb") as handle:
        return parse_catalog(tomllib.load(handle))


def runbook_claims(catalog: Catalog) -> tuple[RunbookClaim, ...]:
    """runbook별 서비스·신호·파라미터 주장 (온톨로지 정합 검사 입력). 값 지정 단계 = 조치 파라미터, 나머지 = 조건·되돌림."""
    claims = []
    for runbook in catalog.runbooks:
        steps = (*runbook.actions, *(runbook.rollback or ()))
        actions = tuple(
            dict.fromkeys(
                step.parameter for step in runbook.actions if step.kind is StepKind.SSM_PUT and step.parameter
            )
        )
        others = tuple(
            dict.fromkeys(
                parameter
                for parameter in (
                    *(step.parameter for step in runbook.rollback or () if step.parameter),
                    *([runbook.check.parameter] if runbook.check else []),
                )
                if parameter not in actions
            )
        )
        channels = frozenset(
            {"ssm-parameter"}
            if runbook.check or any(step.kind is not StepKind.HTTP for step in steps)
            else ()
        )
        claims.append(RunbookClaim(runbook.name, runbook.service, runbook.signals, actions, others, channels))
    return tuple(claims)


def ontology_findings(catalog: Catalog, ontology: Ontology) -> tuple[str, ...]:
    """runbook 목록이 온톨로지와 어긋나는 지점 (정합하면 빈 튜플). 읽기 전용 검사, 목록·선택 규칙 불변."""
    return check_runbooks(ontology, runbook_claims(catalog))
