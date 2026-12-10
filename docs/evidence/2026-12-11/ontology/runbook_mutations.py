"""runbook 정의 변이 시험 (EXP-0104): 결함 변이를 기존 적재 검증과 온톨로지 정합 검사가 각각 몇 건 잡는지, 무해 변이의 오탐.

기존 검증 = `parse_catalog`(Catalog·Runbook 불변식, 예외 = 검출). 온톨로지 검사 = `ontology_findings`(비어 있지 않음 = 검출).
원본 = intelligence/runbooks/testbed.toml 의 runbook 3개. 결과는 표준 출력(JSON 한 줄 + 표).

사용 (저장소 루트): uv run --project intelligence python docs/evidence/2026-12-11/ontology/runbook_mutations.py
"""

import copy
import json
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "intelligence" / "src"))

from incident_intelligence.ontology.domain.standard import standard_ontology  # noqa: E402
from incident_intelligence.remediation.adapters.runbook_catalog import ontology_findings, parse_catalog  # noqa: E402

SOURCE = ROOT / "intelligence" / "runbooks" / "testbed.toml"
OTHER_SERVICE_PARAMETER = "/aiops/target/agent-orchestrator/usage-service-read-timeout"
RESTART_PARAMETER = "/aiops/target/usage-service/reservation-ttl"
UNKNOWN_PARAMETER = "/aiops/target/usage-service/db-max-pool-sise"  # 오타


def steps(raw: dict, *names: str) -> list[dict]:
    for name in names:
        value = raw.get(name)
        if value is not None:
            return value if isinstance(value, list) else [value]
    return []


def replace_parameter(raw: dict, new: str, *, keep_rollback_consistent: bool = True) -> None:
    """조치(ssm-put) 단계 첫 파라미터와 (일관 유지 시) 같은 파라미터의 되돌림·적용 조건 교체."""
    action = steps(raw, "actions", "action")[0]
    old = action["parameter"]
    for step in [*steps(raw, "actions", "action"), *steps(raw, "rollbacks", "rollback")]:
        if step.get("parameter") == old and (keep_rollback_consistent or step is action):
            step["parameter"] = new
    if keep_rollback_consistent and raw.get("check", {}).get("parameter") == old:
        raw["check"]["parameter"] = new


DEFECTS = {
    "service-unknown": lambda raw: raw.update(service="billing-service"),
    "service-other-real": lambda raw: raw.update(
        service="llm-gateway" if raw["service"] != "llm-gateway" else "usage-service"
    ),
    "signal-unknown": lambda raw: raw.update(signals=["QUEUE_BACKLOG"]),
    "signal-not-manifested": lambda raw: raw.update(
        signals=[*raw["signals"], "LATENCY_P95"] if "TIMEOUT" not in raw["signals"] else ["POOL_PENDING"]
    ),
    "parameter-typo-consistent": lambda raw: replace_parameter(raw, UNKNOWN_PARAMETER),
    "parameter-typo-action-only": lambda raw: replace_parameter(
        raw, UNKNOWN_PARAMETER, keep_rollback_consistent=False
    ),
    "parameter-of-unrelated-service": lambda raw: replace_parameter(raw, OTHER_SERVICE_PARAMETER),
    "parameter-needs-restart": lambda raw: replace_parameter(raw, RESTART_PARAMETER),
}
CONTROLS = {
    "control-description": lambda raw: raw.update(description=raw["description"] + " (수정)"),
    "control-autonomy": lambda raw: raw.update(autonomy="L2"),
    "control-verify-seconds": lambda raw: raw.update(verify_seconds=raw["verify_seconds"] + 30),
    "control-action-value": lambda raw: steps(raw, "actions", "action")[0].update(value="12"),
}


def classify(document: dict) -> tuple[bool, bool]:
    """(기존 검증이 거부, 온톨로지 검사가 지적)."""
    try:
        catalog = parse_catalog(document)
    except (ValueError, KeyError):
        return True, False  # 기존 적재 단계에서 거부: 온톨로지 검사까지 도달하지 않음 (기존이 먼저 잡음)
    return False, bool(ontology_findings(catalog, standard_ontology()))


def main() -> int:
    base = tomllib.loads(SOURCE.read_text(encoding="utf-8"))
    rows = []
    for index, raw in enumerate(base["runbook"]):
        for name, mutate in {**DEFECTS, **CONTROLS}.items():
            document = copy.deepcopy(base)
            try:
                mutate(document["runbook"][index])
            except (KeyError, IndexError):
                continue
            if document == base:
                continue  # 변이가 원본과 같음 (해당 없음)
            existing, ontology = classify(document)
            rows.append(
                {
                    "runbook": raw["name"],
                    "mutation": name,
                    "kind": "control" if name in CONTROLS else "defect",
                    "existing": existing,
                    "ontology": ontology,
                }
            )
    defects = [row for row in rows if row["kind"] == "defect"]
    controls = [row for row in rows if row["kind"] == "control"]
    summary = {
        "defects": len(defects),
        "caught_by_existing_load_validation": sum(row["existing"] for row in defects),
        "caught_by_ontology_only": sum(row["ontology"] and not row["existing"] for row in defects),
        "missed_by_both": sum(not row["existing"] and not row["ontology"] for row in defects),
        "controls": len(controls),
        "control_false_positives_existing": sum(row["existing"] for row in controls),
        "control_false_positives_ontology": sum(row["ontology"] for row in controls),
    }
    print(json.dumps(summary, ensure_ascii=False))
    for row in rows:
        print(
            f"{row['kind']:8} {row['runbook']:32} {row['mutation']:32} existing={int(row['existing'])} ontology={int(row['ontology'])}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
