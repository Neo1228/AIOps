"""대표 원인 선정 오프라인 재생 (EXP-0095): 기록된 실험의 알림·Incident를 시간순으로 다시 흘려 분류·조치 계획 결과를 재계산.

평가기 측 도구: 정답 서비스·장애 구간은 trial 결과(`experiments/runs/<trial>/<trial>.json`의 `metrics.faults`,
평가기가 정답 파일에서 기록)에서만 읽음. 분석 코드(`incident_intelligence`)는 정답을 모름 (R4).

재생 범위 (실제 코드 호출): `members_of`·`assemble`·`correlate`(장애 상관·대표 선정), `Fault.lead`, 조치 계획 보류 규칙
(`plan_deferred`: 없으면 이전 판본 규칙 사본), `confidence_of`·`autonomy`(자율도), runbook 선택(`Catalog.candidates`).
재생하지 않는 것: 증거 수집·판정(기록된 알림 판정 `root_cause` 사용), 조치 실행·신호 확인(실제 SSM·Prometheus 없음).

| 가정 | 내용 |
| --- | --- |
| 경로 서비스 | 내보내기에 근거 trace 경로 서비스가 없음 → 모든 Incident 구성원에 진입 서비스(`chat-api`) 경로 포함 (상관 규칙 모듈 한계 절과 같은 가정). 재생 기준선과 기록된 분류 결정의 일치율로 검증 |
| 판정 시각 | 알림 판정 시각 = max(수신 시각, Incident 감지 시각), 판단 보류 알림 = 수신 + 5 s |
| 조치 결과 | 대표 서비스 = 정답 서비스인 runbook 조치 = VERIFIED, 아니면 확인 실패 → 되돌림 → 호출 (실제 신호 확인 없음, 기록된 correct-target 조치 전부 VERIFIED였던 관측 기반 가정) |
| runbook 없음 | 기록된 같은 서비스 조치의 결과(자기 해소 VERIFIED 포함) 재사용, 없으면 호출 1회 |
| 적용 조건 | runbook `check`는 기록된 같은 서비스 runbook 이름 재사용, 없으면 목록 첫 후보 |

사용 (저장소 루트):
  PYTHONPATH=<소스 트리>/intelligence/src uv run --project intelligence python experiments/tools/lead_replay.py \\
      --label after --out docs/evidence/2026-12-09/lead-stability/replay-after.json
"""

from __future__ import annotations

import argparse
import inspect
import json
import subprocess
import sys
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

ROOT = Path(__file__).resolve().parents[2]
sys.path.append(str(ROOT / "intelligence" / "src"))  # PYTHONPATH(소스 트리 지정)가 앞서면 그쪽 우선

import incident_intelligence  # noqa: E402
from incident_intelligence.monitoring.domain.fault_correlation import (  # noqa: E402
    AlertRef,
    CorrelationSettings,
    Fault,
    JudgedAlert,
    Placement,
    TriageRecord,
    assemble,
    correlate,
    evidence_class,
    members_of,
    signature_of,
)
from incident_intelligence.remediation.adapters.runbook_catalog import load_catalog  # noqa: E402
from incident_intelligence.remediation.domain.policy import Confidence, Novelty, autonomy, confidence_of  # noqa: E402
from incident_intelligence.remediation.domain.runbook import Level  # noqa: E402

try:
    from incident_intelligence.remediation.domain.policy import plan_deferred
except ImportError:  # 이전 판본: 조치 계획 보류 규칙이 RunRemediation 내부 → 판본별 같은 규칙 사본
    from incident_intelligence.remediation.application import run_remediation as _run_remediation

    _SATURATION_WAIT = hasattr(_run_remediation, "_lead_evidence")  # P11 이후 판본만 포화 근거 대기

    def plan_deferred(fault: Fault, lead: Any, now: datetime, evidence_window: timedelta) -> bool:
        if now >= fault.primary.detected_at + evidence_window:
            return False
        signature = lead.signature
        if confidence_of(signature, fault.alerts) is Confidence.INSUFFICIENT:
            return True
        if not _SATURATION_WAIT or signature is None:
            return False
        support = [evidence_class(a) for a in fault.alerts if signature_of(a.root_cause) == signature]
        return max(support, default=-1) < 2


_ASSEMBLE_HAS_RESOLVED = "resolved" in inspect.signature(assemble).parameters
ENTRY_SERVICE = "chat-api"
TICK = timedelta(seconds=5)
DEFAULT_EVIDENCE_WINDOW = 90.0
RESOLUTION_WINDOW = timedelta(seconds=120)
ATTRIBUTION_GRACE = timedelta(seconds=60)
DEV_SPLIT_LAST_RUN_DATE = "20261202"  # 개발 집합 = 이 날짜까지의 실행, 보류 집합 = 이후
SEEN_BEFORE_SPLIT = frozenset(
    {"r-20261207-37e8", "r-20261207-462b"}
)  # 분할 규칙 확정 전에 알림 목록을 열람한 실행


def assemble_compat(members: Any, records: Any, activity: Any, resolved: Any) -> Any:
    """`resolved` 인자가 없는 이전 판본(기준선)에서도 같은 호출."""
    if _ASSEMBLE_HAS_RESOLVED:
        return assemble(members, records, activity, resolved)
    return assemble(members, records, activity)


def at(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


@dataclass
class Plan:
    incident_id: str
    planned_at: datetime
    lead_root_cause: str | None
    lead_signature: str | None
    lead_service: str | None
    primary_root_cause: str | None
    confidence: str
    runbook: str | None
    level: int
    novelty: str
    human_calls: int = 0
    approvals: int = 0
    executed: bool = False
    state: str = ""
    wrong_action: bool = False
    assumption: str = ""
    finish_at: datetime | None = None
    unobserved: bool = False
    alert_keys: list[str] = field(default_factory=list)


@dataclass
class Trial:
    name: str
    result: dict[str, Any]
    monitor: dict[str, Any]
    remediation: dict[str, Any]

    @property
    def faults(self) -> list[dict[str, Any]]:
        return self.result["metrics"]["faults"]

    @property
    def evidence_window(self) -> timedelta:
        return timedelta(
            seconds=float(self.result["settings"].get("evidence_window_seconds") or DEFAULT_EVIDENCE_WINDOW)
        )


def load_trials(runs_dir: Path, names: list[str] | None) -> list[Trial]:
    trials = []
    for path in sorted(runs_dir.glob("p*/p*.json")):
        if names and path.parent.name not in names:
            continue
        result = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(result, dict) or "metrics" not in result or len(result.get("exports", [])) != 2:
            continue
        if not result["metrics"].get("faults"):
            continue  # 재집계(recheck) 파일: 장애 목록 없음, 같은 스키마 중복 집계 방지
        monitor_path, remediation_path = (ROOT / p for p in result["exports"])
        if not monitor_path.exists() or not remediation_path.exists():
            continue
        trials.append(
            Trial(
                result["name"],
                result,
                json.loads(monitor_path.read_text(encoding="utf-8")),
                json.loads(remediation_path.read_text(encoding="utf-8")),
            )
        )
    return trials


def judged_rows(trial: Trial) -> list[tuple[datetime, JudgedAlert]]:
    incidents = {row["incident_id"]: row for row in trial.monitor["incidents"]}
    rows = []
    for alert in trial.monitor["alerts"]:
        incident = incidents.get(alert["incident_id"]) if alert["incident_id"] else None
        received = at(alert["received_at"])
        detected = at(incident["detected_at"]) if incident else None
        judged_at = max(received, detected) if detected else received + TICK
        ref = AlertRef(
            alert["alert_key"],
            alert["signal"],
            alert["service"],
            at(alert["onset"]),
            alert["threshold"],
            alert["root_cause"],
        )
        rows.append(
            (
                judged_at,
                JudgedAlert(
                    alert=ref,
                    group_key=alert["group_key"],
                    judged_at=judged_at,
                    incident_id=UUID(alert["incident_id"]) if alert["incident_id"] else None,
                    incident_detected_at=detected,
                    path_services=frozenset({ENTRY_SERVICE}) if incident else frozenset(),
                ),
            )
        )
    return sorted(rows, key=lambda item: (item[0], item[1].alert.alert_key))


def recorded_runbooks(trial: Trial) -> dict[str, dict[str, Any]]:
    """기록된 조치를 대표 서비스별로 색인 (적용 조건·결과 재사용)."""
    executed = {
        t["remediation_id"] for t in trial.remediation["transitions"] if t["reason"] == "ACTION_EXECUTED"
    }
    by_service: dict[str, dict[str, Any]] = {}
    for row in trial.remediation["remediations"]:
        by_service.setdefault(row["root_service"], {**row, "executed": row["remediation_id"] in executed})
    return by_service


def expected_service_at(trial: Trial, moment: datetime) -> str | None:
    """계획 시각이 속한 장애 구간(시작 − 60 s ~ 해제 + 유예)의 정답 서비스 (평가기 측 정보, 분석 코드 미전달)."""
    for fault in trial.faults:
        start = at(fault.get("inject_started")) or at(fault.get("injection_applied"))
        if start is None:
            continue
        end = at(fault.get("injection_removed")) or at(fault.get("ended_at")) or start
        if start - timedelta(seconds=60) <= moment <= end + ATTRIBUTION_GRACE:
            return fault["expected_service"]
    return None


def recorded_by_incident(trial: Trial) -> dict[str, dict[str, Any]]:
    executed = {
        t["remediation_id"] for t in trial.remediation["transitions"] if t["reason"] == "ACTION_EXECUTED"
    }
    return {
        row["incident_id"]: {**row, "executed": row["remediation_id"] in executed}
        for row in trial.remediation["remediations"]
    }


def simulate(trial: Trial, catalog: Any) -> tuple[list[Plan], list[dict[str, Any]]]:
    rows = judged_rows(trial)
    if not rows:
        return [], []
    settings = CorrelationSettings(timedelta(seconds=60), timedelta(seconds=10))
    evidence_window = trial.evidence_window
    recorded = recorded_runbooks(trial)
    by_incident = recorded_by_incident(trial)
    recorded_primaries = {
        d["incident_id"]
        for d in trial.monitor["decisions"]
        if d["action"] == "REMEDIATE" and d["incident_id"]
    }
    recorded_finish = {
        row["incident_id"]: at(row["finished_at"])
        for row in trial.remediation["remediations"]
        if row["finished_at"]
    }
    records: list[TriageRecord] = []
    decisions: list[dict[str, Any]] = []
    plans: dict[str, Plan] = {}
    seen_signatures: list[tuple[str, str]] = []  # (incident_id, signature)
    history: list[
        tuple[str, str, str, str | None, str]
    ] = []  # (runbook, signature, state, fingerprint, proposed)
    now = rows[0][0]
    end = rows[-1][0] + evidence_window + RESOLUTION_WINDOW + timedelta(seconds=30)
    while now <= end:
        visible = [row for judged_at, row in rows if judged_at <= now]
        activity = {
            UUID(p.incident_id): min(now, p.finish_at) if p.finish_at else now for p in plans.values()
        }
        resolved = [
            UUID(p.incident_id)
            for p in plans.values()
            if p.state == "VERIFIED" and p.finish_at and p.finish_at <= now
        ]
        pending, faults = assemble_compat(members_of(visible), records, activity, resolved)
        for assignment in correlate(pending, faults, now, settings):
            member = assignment.member
            if assignment.placement is Placement.PRIMARY:
                record = TriageRecord(member.subject, "REMEDIATE", "NEW_SIGNATURE", member.incident_id)
                seen_signatures.append((str(member.incident_id), member.signature or ""))
            elif assignment.placement is Placement.CORRELATE:
                assert assignment.primary is not None
                record = TriageRecord(
                    member.subject,
                    "CORRELATE",
                    "SAME_FAULT",
                    member.incident_id,
                    assignment.primary.incident_id,
                )
            else:
                record = TriageRecord(member.subject, "PAGE", "DEFERRED", member.incident_id)
            records.append(record)
            decisions.append(
                {
                    "at": now.isoformat(),
                    "subject": member.subject,
                    "placement": assignment.placement.value,
                    "root_cause": member.root_cause,
                    "alerts": [a.alert_key for a in member.alerts],
                    "primary_incident": str(assignment.primary.incident_id) if assignment.primary else None,
                }
            )
        pending, faults = assemble_compat(members_of(visible), records, activity, resolved)
        for fault in sorted(faults, key=lambda f: f.primary.detected_at):
            key = str(fault.incident_id)
            if fault.action != "REMEDIATE" or key in plans:
                continue
            lead = fault.lead
            if plan_deferred(fault, lead, now, evidence_window):
                continue
            plan = plan_of(fault, lead, now, catalog, recorded, history, seen_signatures)
            if plan is None:
                continue  # 자기 해소 재확인 대기 (runbook 없음)
            settle_plan(
                plan,
                expected_service_at(trial, now),
                recorded,
                by_incident,
                recorded_finish,
                recorded_primaries,
            )
            plans[key] = plan
            history.append(
                (
                    plan.runbook or "",
                    plan.lead_signature or "",
                    plan.state,
                    plan_fingerprint(catalog, plan),
                    now.isoformat(),
                )
            )
        now += TICK
    _, final_faults = assemble_compat(members_of([row for _, row in rows]), records, {}, [])
    for fault in final_faults:
        if str(fault.incident_id) in plans:
            plans[str(fault.incident_id)].alert_keys = [a.alert_key for a in fault.alerts]
    return list(plans.values()), decisions


def plan_fingerprint(catalog: Any, plan: Plan) -> str | None:
    return catalog.get(plan.runbook).fingerprint() if plan.runbook else None


def plan_of(
    fault: Fault,
    lead: Any,
    now: datetime,
    catalog: Any,
    recorded: dict[str, dict[str, Any]],
    history: list[tuple[str, str, str, str | None, str]],
    seen_signatures: list[tuple[str, str]],
) -> Plan | None:
    signature = lead.signature
    root_service = signature.split(" ")[0] if signature else None
    signals = {alert.signal for alert in fault.alerts}
    confidence = confidence_of(signature, fault.alerts)
    candidates = catalog.candidates(root_service, signals)
    runbook = None
    if candidates:
        recorded_name = (recorded.get(root_service) or {}).get("runbook")
        default = next((c for c in candidates if c.check is None or c.check.below is None), candidates[0])
        runbook = next((c for c in candidates if c.name == recorded_name), default)
    incident_id = str(fault.incident_id)
    seen = bool(signature) and any(sig == signature and inc != incident_id for inc, sig in seen_signatures)
    novelty = Novelty.REPEAT if seen else Novelty.NEW
    latest = None
    if runbook and signature:
        latest = next(
            ((s, f) for name, sig, s, f, _ in reversed(history) if name == runbook.name and sig == signature),
            None,
        )
    fingerprint = runbook.fingerprint() if runbook else None
    verified_now = bool(latest and latest[0] == "VERIFIED" and latest[1] == fingerprint)
    level = autonomy(
        runbook.autonomy if runbook else None,
        confidence,
        novelty,
        verified_now,
        requires_approval=runbook.requires_approval if runbook else True,
        reversible=runbook.reversible if runbook else False,
        blast_radius=runbook.blast_radius if runbook else "",
        has_history=latest is not None,
    )
    plan = Plan(
        incident_id,
        now,
        lead.root_cause,
        signature,
        root_service,
        fault.primary.root_cause,
        confidence.value,
        runbook.name if runbook else None,
        int(level),
        novelty.value,
        alert_keys=[a.alert_key for a in fault.alerts],
    )
    return plan


ASSUMED_VERIFY_SECONDS = (
    90.0  # 기록에 같은 장애 조치가 없을 때 조치 실행 → 확인 완료 가정 (기록 중앙값 근처, 아래 보고서 참고)
)


def settle_plan(
    plan: Plan,
    expected: str | None,
    recorded: dict[str, dict[str, Any]],
    by_incident: dict[str, dict[str, Any]],
    recorded_finish: dict[str, datetime],
    recorded_primaries: set[str],
) -> None:
    """조치 결과 가정 적용 (모듈 문서 `조치 결과`·`runbook 없음`). expected = None: 장애 구간 밖 계획 (조치 미실행 가정)."""
    level = Level(plan.level)
    plan.finish_at = plan.planned_at
    seen = by_incident.get(plan.incident_id)
    if seen is None and plan.incident_id in recorded_primaries:
        # 기록 시스템이 이 장애를 대표로 결정했으나 조치 계획 전에 시험이 끝남: 결과 미관측 (호출·조치 집계 제외)
        plan.state, plan.unobserved = "UNOBSERVED", True
        plan.assumption = "기록에 조치 계획 없음(시험 종료): 결과 미관측"
        return
    if (
        seen
        and seen["root_service"] == plan.lead_service
        and seen["executed"]
        and plan.runbook == seen["runbook"]
        and level not in (Level.L0, Level.L1)
    ):  # 같은 장애·같은 대표 서비스·같은 runbook이 실제 실행된 기록: 관측된 결과 사용
        plan.executed = True
        plan.approvals = 1 if level is Level.L2 else 0
        plan.state = "VERIFIED" if seen["state"] == "VERIFIED" else "PAGED"
        plan.human_calls = 0 if plan.state == "VERIFIED" else 1
        plan.wrong_action = expected is not None and plan.lead_service != expected
        plan.assumption = "기록된 실제 조치 결과 사용"
        plan.finish_at = recorded_finish.get(plan.incident_id, plan.planned_at)
        return
    if plan.runbook is None or level in (Level.L0, Level.L1) or expected is None:
        twin = recorded.get(plan.lead_service or "")
        if (
            plan.runbook is None
            and twin
            and twin["state"] == "VERIFIED"
            and twin["reason"] == "SIGNALS_NORMAL"
            and not twin["executed"]
        ):
            plan.state, plan.assumption = "VERIFIED", "자기 해소: 기록된 같은 서비스 SIGNALS_NORMAL 재사용"
            plan.finish_at = recorded_finish.get(twin["incident_id"], plan.planned_at)
            return
        plan.state, plan.human_calls = "PAGED", 1
        return
    if level is Level.L2:
        plan.approvals = 1
    plan.executed = True
    if plan.lead_service == expected:
        plan.state = "VERIFIED"
        plan.assumption = "정답 서비스 조치 = VERIFIED 가정"
        plan.finish_at = recorded_finish.get(plan.incident_id) or plan.planned_at + timedelta(
            seconds=ASSUMED_VERIFY_SECONDS
        )
    else:
        plan.state, plan.human_calls, plan.wrong_action = "PAGED", 1, True
        plan.assumption = "오서비스 조치 → 확인 실패·되돌림·호출 가정"


def attribute(
    plans: list[Plan], decisions_alerts: dict[str, datetime], faults: list[dict[str, Any]]
) -> dict[str, str | None]:
    """계획 → 장애 실행 (장애 구간 [inject 시작, 해제 + 유예] 안 구성 알림 최다 득표). 평가기와 같은 규칙."""
    windows = []
    for fault in faults:
        start = at(fault.get("inject_started")) or at(fault.get("injection_applied"))
        if start is None:
            continue
        end = at(fault.get("injection_removed")) or at(fault.get("ended_at")) or start
        windows.append((fault["run_id"], start, end + ATTRIBUTION_GRACE))
    result: dict[str, str | None] = {}
    for plan in plans:
        votes: Counter[str] = Counter()
        for key in plan.alert_keys:
            onset = decisions_alerts.get(key)
            for run_id, low, high in windows:
                if onset and low <= onset <= high:
                    votes[run_id] += 1
        result[plan.incident_id] = votes.most_common(1)[0][0] if votes else None
    return result


def score_trial(trial: Trial, catalog: Any) -> dict[str, Any]:
    plans, decisions = simulate(trial, catalog)
    onsets = {a["alert_key"]: at(a["onset"]) for a in trial.monitor["alerts"]}
    runs = attribute(plans, onsets, trial.faults)
    out_faults = []
    for fault in trial.faults:
        mine = sorted(
            (p for p in plans if runs.get(p.incident_id) == fault["run_id"]), key=lambda p: p.planned_at
        )
        deferred = sum(
            1
            for d in decisions
            if d["placement"] == "DEFERRED" and (o := onsets.get(d["alerts"][0])) and window_has(fault, o)
        )
        calls = sum(p.human_calls for p in mine) + deferred
        approvals = sum(p.approvals for p in mine)
        verified = any(p.state == "VERIFIED" for p in mine)
        handled = any(p.lead_service == fault["expected_service"] for p in mine)
        quiet = calls + approvals == 0
        first_correct = None if not mine else mine[0].lead_service == fault["expected_service"]
        out_faults.append(
            {
                "run_id": fault["run_id"],
                "scenario_id": fault["scenario_id"],
                "status": fault["status"],
                "expected_service": fault["expected_service"],
                "plans": [
                    {
                        "incident_id": p.incident_id,
                        "lead_root_cause": p.lead_root_cause,
                        "primary_root_cause": p.primary_root_cause,
                        "confidence": p.confidence,
                        "runbook": p.runbook,
                        "level": p.level,
                        "novelty": p.novelty,
                        "state": p.state,
                        "human_calls": p.human_calls,
                        "approvals": p.approvals,
                        "wrong_action": p.wrong_action,
                        "assumption": p.assumption,
                        "planned_after_inject_s": round(
                            (
                                p.planned_at - (at(fault.get("inject_started")) or p.planned_at)
                            ).total_seconds(),
                            1,
                        ),
                    }
                    for p in mine
                ],
                "lead_correct": None if not mine else handled,
                "first_plan_lead_correct": first_correct,
                "plan_count": len(mine),
                "extra_plans_wrong_lead": sum(
                    1 for p in mine[1:] if p.lead_service != fault["expected_service"]
                ),
                "human_calls": calls,
                "human_approvals": approvals,
                "human_interventions": calls + approvals,
                "calls_on_wrong_lead": sum(
                    p.human_calls for p in mine if p.lead_service != fault["expected_service"]
                ),
                "auto_resolved": handled and verified and quiet,
                "false_auto_resolved": (not handled) and verified and quiet,
                "wrong_actions": sum(1 for p in mine if p.wrong_action),
                "recorded": {
                    "root_causes": fault["root_causes"],
                    "human_interventions": fault["human_interventions"],
                    "auto_resolved": fault["auto_resolved"],
                    "plans": len(fault["remediations"]),
                    "handled": any(
                        r["root_service"] == fault["expected_service"] for r in fault["remediations"]
                    ),
                    "false_auto_resolved": bool(fault["auto_resolved"])
                    and not any(
                        r["root_service"] == fault["expected_service"] for r in fault["remediations"]
                    ),
                    "wrong_actions": fault["wrong_actions"],
                    "remediations": [
                        (r["root_service"], r["runbook"], r["level"], r["state"])
                        for r in fault["remediations"]
                    ],
                },
            }
        )
    stray = [p for p in plans if runs.get(p.incident_id) is None]
    recorded_primary = {
        d["incident_id"]
        for d in trial.monitor["decisions"]
        if d["action"] in ("REMEDIATE", "PAGE", "AUTO_CLOSE") and d["incident_id"]
    }
    replay_primary = {
        d["subject"].removeprefix("incident:") for d in decisions if d["placement"] == "PRIMARY"
    }
    fidelity = {
        "recorded_primaries": len(recorded_primary),
        "replay_primaries": len(replay_primary),
        "same_primaries": len(recorded_primary & replay_primary),
    }
    return {"trial": trial.name, "faults": out_faults, "unattributed_plans": len(stray), "fidelity": fidelity}


def window_has(fault: dict[str, Any], onset: datetime) -> bool:
    start = at(fault.get("inject_started")) or at(fault.get("injection_applied"))
    if start is None:
        return False
    end = at(fault.get("injection_removed")) or at(fault.get("ended_at")) or start
    return start <= onset <= end + ATTRIBUTION_GRACE


def run_date(run_id: str) -> str:
    return run_id.split("-")[1]


def split_of(run_id: str) -> str:
    return "dev" if run_date(run_id) <= DEV_SPLIT_LAST_RUN_DATE else "held-out"


def rate(numerator: int, denominator: int) -> float | None:
    return round(numerator / denominator, 4) if denominator else None


def aggregate(faults: list[dict[str, Any]]) -> dict[str, Any]:
    """채점 대상 = 완료된 장애 실행 중 정답 서비스 있는 실행 (정책 거절 실행은 호출 정밀도 분모에만)."""
    valid = [f for f in faults if f["status"] == "completed" and f["expected_service"]]
    planned = [f for f in valid if f["plan_count"]]
    calls = sum(f["human_calls"] for f in valid)
    approvals = sum(f["human_approvals"] for f in valid)
    correct_calls = sum(f["human_calls"] - f["calls_on_wrong_lead"] for f in valid)
    return {
        "faults": len(valid),
        "faults_with_plan": len(planned),
        "lead_correct": sum(1 for f in planned if f["lead_correct"]),
        "lead_accuracy": rate(sum(1 for f in planned if f["lead_correct"]), len(planned)),
        "extra_plans_wrong_lead": sum(f["extra_plans_wrong_lead"] for f in valid),
        "human_calls": calls,
        "calls_on_wrong_lead": sum(f["calls_on_wrong_lead"] for f in valid),
        "unnecessary_calls_on_wrong_lead_rate": rate(
            sum(f["calls_on_wrong_lead"] for f in valid), len(valid)
        ),
        "human_approvals": approvals,
        "human_interventions": calls + approvals,
        "interventions_per_fault": rate(calls + approvals, len(valid)),
        "auto_resolved": sum(1 for f in valid if f["auto_resolved"]),
        "auto_resolution_rate": rate(sum(1 for f in valid if f["auto_resolved"]), len(valid)),
        "false_auto_resolved": sum(1 for f in valid if f["false_auto_resolved"]),
        "first_plan_lead_correct": sum(1 for f in planned if f["first_plan_lead_correct"]),
        "wrong_actions": sum(f["wrong_actions"] for f in valid),
        "wrong_action_rate": rate(sum(f["wrong_actions"] for f in valid), len(valid)),
        "human_call_precision_proxy": rate(correct_calls, calls),
    }


def aggregate_recorded(faults: list[dict[str, Any]]) -> dict[str, Any]:
    valid = [f for f in faults if f["status"] == "completed" and f["expected_service"]]
    calls_rec = sum(f["recorded"]["human_interventions"] for f in valid)
    planned = [f for f in valid if f["recorded"]["plans"]]
    unhandled = [f for f in planned if not f["recorded"]["handled"]]
    return {
        "faults": len(valid),
        "faults_with_plan": len(planned),
        "lead_correct": len(planned) - len(unhandled),
        "lead_accuracy": rate(len(planned) - len(unhandled), len(planned)),
        "interventions_on_unhandled_faults": sum(f["recorded"]["human_interventions"] for f in unhandled),
        "human_interventions": calls_rec,
        "interventions_per_fault": rate(calls_rec, len(valid)),
        "auto_resolved": sum(1 for f in valid if f["recorded"]["auto_resolved"]),
        "auto_resolution_rate": rate(sum(1 for f in valid if f["recorded"]["auto_resolved"]), len(valid)),
        "false_auto_resolved": sum(1 for f in valid if f["recorded"]["false_auto_resolved"]),
        "wrong_actions": sum(f["recorded"]["wrong_actions"] for f in valid),
        "wrong_action_rate": rate(sum(f["recorded"]["wrong_actions"] for f in valid), len(valid)),
    }


def export_fixture(
    trial: Trial, run_id: str, out: Path, before_seconds: float = 200.0, after_seconds: float = 60.0
) -> None:
    """기록된 알림·Incident·조치 종료 시각 중 장애 구간 주변만 단위 시험 입력(JSON)으로 추출. 정답 정보 미포함."""
    fault = next(f for f in trial.faults if f["run_id"] == run_id)
    start = at(fault.get("inject_started")) or at(fault["injection_applied"])
    end = at(fault.get("injection_removed")) or at(fault["ended_at"])
    low, high = start - timedelta(seconds=before_seconds), end + timedelta(seconds=after_seconds)
    alerts = [a for a in trial.monitor["alerts"] if low <= at(a["onset"]) <= high]
    keys = {a["incident_id"] for a in alerts if a["incident_id"]}
    payload = {
        "source": {
            "trial": trial.name,
            "run_id": run_id,
            "exports": trial.result["exports"],
            "extract": "python experiments/tools/lead_replay.py --label fixture --out /dev/null "
            f"--trial {trial.name} --fixture-run {run_id} --fixture-out <경로>",
        },
        "alerts": alerts,
        "incidents": [i for i in trial.monitor["incidents"] if i["incident_id"] in keys],
        "remediations": [
            {
                k: r[k]
                for k in (
                    "incident_id",
                    "state",
                    "reason",
                    "runbook",
                    "root_service",
                    "proposed_at",
                    "finished_at",
                )
            }
            for r in trial.remediation["remediations"]
            if r["incident_id"] in keys
        ],
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def git_head() -> str | None:
    done = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True, check=False)
    return done.stdout.strip() or None


def compare(before_path: Path, after_path: Path, out: Path | None) -> int:
    """같은 입력 재생 결과 2개의 지표별 전후 표와 계획이 달라진 장애 목록."""
    before = json.loads(before_path.read_text(encoding="utf-8"))
    after = json.loads(after_path.read_text(encoding="utf-8"))
    lines = [f"before: {before['label']} ({before.get('git_head')}), after: {after['label']}", ""]
    for split in ("all", "dev", "held-out", "held-out-unseen"):
        lines.append(f"[{split}]")
        for key, value in before["summary"][split].items():
            other = after["summary"][split][key]
            lines.append(f"  {key:42} {value!s:>8} -> {other!s:>8}{'   *' if value != other else ''}")
        lines.append("")
    changed = []
    index = {(f["trial"], f["run_id"]): f for f in after["faults"]}
    for fault in before["faults"]:
        other = index[(fault["trial"], fault["run_id"])]
        if fault["plans"] != other["plans"]:
            changed.append(
                {
                    "trial": fault["trial"],
                    "run_id": fault["run_id"],
                    "split": fault["split"],
                    "status": fault["status"],
                    "expected_service": fault["expected_service"],
                    "before_plans": [(p["lead_root_cause"], p["level"], p["state"]) for p in fault["plans"]],
                    "after_plans": [(p["lead_root_cause"], p["level"], p["state"]) for p in other["plans"]],
                }
            )
    lines.append(f"계획이 달라진 장애 {len(changed)}건 (실행 상태 무관, 점수 집계는 completed만):")
    for item in changed:
        lines.append(
            f"  {item['trial']} {item['run_id']} {item['status']} {item['before_plans']} -> {item['after_plans']}"
        )
    lines += ["", "채점 대상 장애 실행 (분할, trial, run_id, 시나리오 종류, 정답 서비스):"]
    for fault in after["faults"]:
        if fault["status"] == "completed" and fault["expected_service"]:
            lines.append(
                f"  {fault['split']:8} {fault['trial']:6} {fault['run_id']} {fault['scenario_id']} {fault['expected_service']}"
            )
    text = "\n".join(lines)
    print(text)
    if out is not None:
        out.write_text(text + "\n", encoding="utf-8")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--label", help="결과 표지 (before·after)")
    parser.add_argument(
        "--compare", nargs=2, type=Path, metavar=("BEFORE", "AFTER"), help="재생 결과 2개 비교"
    )
    parser.add_argument("--runs-dir", type=Path, default=ROOT / "experiments" / "runs")
    parser.add_argument("--trial", action="append", help="특정 trial만 (반복 지정)")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--fixture-run", help="재생 대신 이 장애 실행 주변 알림을 단위 시험 입력으로 추출")
    parser.add_argument("--fixture-out", type=Path, help="--fixture-run 출력 경로")
    args = parser.parse_args(argv)
    if args.compare:
        return compare(args.compare[0], args.compare[1], args.out)
    if not args.label or (args.out is None and not args.fixture_run):
        parser.error("재생에는 --label과 --out 필요")
    if args.fixture_run:
        (trial,) = load_trials(args.runs_dir, args.trial)
        export_fixture(trial, args.fixture_run, args.fixture_out)
        return 0
    catalog = load_catalog(ROOT / "intelligence" / "runbooks" / "testbed.toml")
    trials = load_trials(args.runs_dir, args.trial)
    results = [score_trial(trial, catalog) for trial in trials]
    faults = [
        {**f, "trial": r["trial"], "split": split_of(f["run_id"])} for r in results for f in r["faults"]
    ]
    summary = {
        "all": aggregate(faults),
        "dev": aggregate([f for f in faults if f["split"] == "dev"]),
        "held-out": aggregate([f for f in faults if f["split"] == "held-out"]),
        "held-out-unseen": aggregate(
            [f for f in faults if f["split"] == "held-out" and f["run_id"] not in SEEN_BEFORE_SPLIT]
        ),
    }
    fidelity = {
        "primaries_recorded": sum(r["fidelity"]["recorded_primaries"] for r in results),
        "primaries_replayed": sum(r["fidelity"]["replay_primaries"] for r in results),
        "primaries_same": sum(r["fidelity"]["same_primaries"] for r in results),
        "per_trial": {r["trial"]: r["fidelity"] for r in results},
    }
    recorded = {
        "all": aggregate_recorded(faults),
        "dev": aggregate_recorded([f for f in faults if f["split"] == "dev"]),
        "held-out": aggregate_recorded([f for f in faults if f["split"] == "held-out"]),
    }
    output = {
        "label": args.label,
        "source_tree": str(Path(incident_intelligence.__file__).resolve().parents[1]),
        "git_head": git_head(),
        "split_rule": f"개발 = 실행 날짜 ≤ {DEV_SPLIT_LAST_RUN_DATE}(p9~p18d), 보류 = 이후(p19~p28o). 분할 전 열람 실행: {sorted(SEEN_BEFORE_SPLIT)}",
        "trials": [t.name for t in trials],
        "summary": summary,
        "recorded_as_run": recorded,
        "replay_fidelity": fidelity,
        "faults": faults,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"summary": summary, "recorded_as_run": recorded}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
