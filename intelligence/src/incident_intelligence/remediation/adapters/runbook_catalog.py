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
