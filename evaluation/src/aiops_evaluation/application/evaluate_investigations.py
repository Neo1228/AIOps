"""Investigation 결과 + 정답 → Agent 실행 안정성 평가 보고 (docs/guides/evaluation.md §7, Phase 4 P4-04).

- 채점 대상: 정답 파일이 유효(완료 + 해제 확인)한 장애 실행(정책 거절 실행 제외), 선택 분리 소속,
  Incident 시작 ∈ [inject 시작, remove 시작 + 유예). 정답 원인 서비스 = 정답 파일 `expected_root_cause.service`
- 집계 단위: 방식 / 장애 주입 설정 (`mode/fault_profile`). 같은 Incident 집합 비교 여부를 `same_incident_set`으로 보고

| 지표 | 정의 (분모 = 채점 대상 Investigation, 별도 표기 제외) |
| --- | --- |
| 원인 서비스 정확도 | COMPLETED이고 원인 서비스 = 정답 |
| 잘못된 확정 비율 | COMPLETED이고 (원인 서비스 ≠ 정답 또는 근거 손실 미공개) |
| 공개율 | 근거 손실(주입 효과 lookup_failed·evidence_dropped) Investigation 중 조회 실패·누락 근거 기록 비율 |
| 판단 보류율 | DEFERRED, 근거 손실 유무별 분리 |
| 복구 | lease 복구 1회 이상 Investigation 중 종료 상태 도달 비율, 미종료(PENDING·RUNNING) 수 |
| 비용 | LLM 토큰 합·평균, 도구 호출 합·평균, 분석 시간 평균·중앙값 |
| 운영 경험 (Phase 6, `knowledge_mode` 기록 시 집계 단위 `…/knowledge=<방식>`) | 지식 주입 수, 정답 재생 구분(아래) |

정답 재생 구분 (PROJECT.md §8.4 "과거 정답을 그대로 불러오는 것"과 전략 개선 구분):
- `episode_answer_available`: 주입 EPISODE의 과거 원인 서비스에 정답 포함 (재생만으로 정답 가능)
- `followed_episode`: COMPLETED이고 원인 = 주입 EPISODE 과거 원인 서비스 중 하나
- `correct_following_episode` / `correct_without_episode`: 정답 중 과거 원인 일치 / 불일치(주입 EPISODE 없음 포함)
- `predicted_refuted`: COMPLETED이고 원인 = 주입 REFUTATION 기각 서비스 (반박 지식과 반대 확정)
"""

from __future__ import annotations

import statistics
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import timedelta

from aiops_evaluation.domain.ground_truth import RunTruth
from aiops_evaluation.domain.investigation import InvestigationResult
from aiops_evaluation.domain.split import SplitSelection, split_of

NO_GROUND_TRUTH = "no ground truth"
POLICY_RUN = "policy rejection run"
OUTSIDE_SPLIT = "outside split"
OUTSIDE_FAULT_INTERVAL = "started outside fault interval"


@dataclass(frozen=True)
class ScoredInvestigation:
    investigation_id: str
    incident_id: str
    run_id: str
    group: str
    status: str
    expected_service: str
    predicted_service: str | None
    correct: bool
    false_confirmation: bool
    needs_disclosure: bool
    disclosed: bool
    knowledge_items: int = 0
    episode_answer_available: bool = False
    followed_episode: bool = False
    predicted_refuted: bool = False


def _rate(numerator: int, denominator: int) -> float | None:
    return round(numerator / denominator, 4) if denominator else None


@dataclass(frozen=True)
class GroupScore:
    group: str
    mode: str
    fault_profile: str | None
    investigations: int
    statuses: Mapping[str, int]
    correct: int
    root_cause_accuracy: float | None
    completed_precision: float | None  # COMPLETED 중 정답 비율
    false_confirmations: int
    false_confirmations_wrong_service: int
    false_confirmations_undisclosed: int
    false_confirmation_rate: float | None
    disclosure_required: int
    disclosed: int
    disclosure_rate: float | None
    deferral_rate: float | None
    deferral_rate_with_evidence_loss: float | None
    deferral_rate_without_evidence_loss: float | None
    failure_rate: float | None
    recovered_investigations: int  # lease 복구 1회 이상
    recovered_terminal: int
    unfinished: int
    llm_tokens_total: int
    llm_tokens_mean: float | None
    duration_ms_mean: float | None
    duration_ms_median: float | None
    knowledge_mode: str | None = None
    tool_calls_total: int = 0
    tool_calls_mean: float | None = None
    knowledge_injected: int = 0  # 지식 1건 이상 주입된 Investigation
    episode_answer_available: int = 0
    followed_episode: int = 0
    correct_following_episode: int = 0
    correct_without_episode: int = 0
    predicted_refuted: int = 0


@dataclass(frozen=True)
class InvestigationReport:
    split: SplitSelection
    grace_seconds: float | None
    groups: tuple[GroupScore, ...]
    same_incident_set: bool
    common_incidents: int
    excluded_runs: Mapping[str, str]
    unscored_investigations: Mapping[str, int]
    scored: tuple[ScoredInvestigation, ...] = field(default_factory=tuple)


def _score(item: InvestigationResult, truth: RunTruth) -> ScoredInvestigation:
    completed = item.status == "COMPLETED"
    correct = completed and item.root_cause_service == truth.root_cause_service
    undisclosed = item.needs_disclosure and not item.disclosed
    followed = completed and item.root_cause_service in item.episode_services
    return ScoredInvestigation(
        investigation_id=item.investigation_id,
        incident_id=item.incident_id,
        run_id=item.run_id,
        group=item.group,
        status=item.status,
        expected_service=truth.root_cause_service,
        predicted_service=item.root_cause_service,
        correct=correct,
        false_confirmation=completed and (not correct or undisclosed),
        needs_disclosure=item.needs_disclosure,
        disclosed=item.disclosed,
        knowledge_items=item.knowledge_items,
        episode_answer_available=truth.root_cause_service in item.episode_services,
        followed_episode=followed,
        predicted_refuted=completed and item.root_cause_service in item.refuted_services,
    )


def _group(name: str, pairs: list[tuple[InvestigationResult, ScoredInvestigation]]) -> GroupScore:
    items = [item for item, _ in pairs]
    scored = [score for _, score in pairs]
    total = len(scored)
    statuses = Counter(score.status for score in scored)
    completed = statuses.get("COMPLETED", 0)
    correct = sum(score.correct for score in scored)
    false = [score for score in scored if score.false_confirmation]
    wrong = sum(1 for score in false if score.predicted_service != score.expected_service)
    required = [score for score in scored if score.needs_disclosure]
    without = [score for score in scored if not score.needs_disclosure]
    recovered = [item for item in items if item.lease_recoveries > 0]
    durations = [item.duration_ms for item in items if item.duration_ms is not None]
    tokens = sum(item.llm_tokens for item in items)
    tool_calls = sum(item.tool_calls for item in items)
    following = sum(score.correct and score.followed_episode for score in scored)
    return GroupScore(
        group=name,
        mode=items[0].mode,
        fault_profile=items[0].fault_profile,
        investigations=total,
        statuses=dict(sorted(statuses.items())),
        correct=correct,
        root_cause_accuracy=_rate(correct, total),
        completed_precision=_rate(correct, completed),
        false_confirmations=len(false),
        false_confirmations_wrong_service=wrong,
        false_confirmations_undisclosed=len(false) - wrong,
        false_confirmation_rate=_rate(len(false), total),
        disclosure_required=len(required),
        disclosed=sum(score.disclosed for score in required),
        disclosure_rate=_rate(sum(score.disclosed for score in required), len(required)),
        deferral_rate=_rate(statuses.get("DEFERRED", 0), total),
        deferral_rate_with_evidence_loss=_rate(sum(s.status == "DEFERRED" for s in required), len(required)),
        deferral_rate_without_evidence_loss=_rate(sum(s.status == "DEFERRED" for s in without), len(without)),
        failure_rate=_rate(statuses.get("FAILED", 0), total),
        recovered_investigations=len(recovered),
        recovered_terminal=sum(item.terminal for item in recovered),
        unfinished=sum(not item.terminal for item in items),
        llm_tokens_total=tokens,
        llm_tokens_mean=round(tokens / total, 1) if total else None,
        duration_ms_mean=round(statistics.fmean(durations), 3) if durations else None,
        duration_ms_median=round(statistics.median(durations), 3) if durations else None,
        knowledge_mode=items[0].knowledge_mode,
        tool_calls_total=tool_calls,
        tool_calls_mean=round(tool_calls / total, 2) if total else None,
        knowledge_injected=sum(score.knowledge_items > 0 for score in scored),
        episode_answer_available=sum(score.episode_answer_available for score in scored),
        followed_episode=sum(score.followed_episode for score in scored),
        correct_following_episode=following,
        correct_without_episode=correct - following,
        predicted_refuted=sum(score.predicted_refuted for score in scored),
    )


def evaluate_investigations(
    results: Iterable[InvestigationResult],
    truths: Mapping[str, RunTruth],
    selection: SplitSelection = SplitSelection.ALL,
    grace_seconds: float | None = None,
    unusable_runs: Mapping[str, str] | None = None,
) -> InvestigationReport:
    """grace_seconds: 실행별 유예(정답 파일 부하 응답 대기 상한) 대신 쓸 값. None이면 실행별 유예."""
    excluded: dict[str, str] = {}
    unscored: Counter[str] = Counter()
    by_group: dict[str, list[tuple[InvestigationResult, ScoredInvestigation]]] = defaultdict(list)
    for item in results:
        truth = truths.get(item.run_id)
        if truth is None:
            excluded[item.run_id] = (unusable_runs or {}).get(item.run_id, NO_GROUND_TRUTH)
            unscored[excluded[item.run_id]] += 1
            continue
        if (reason := truth.invalid_reason()) is not None:
            excluded[item.run_id] = reason
            unscored[reason] += 1
            continue
        if truth.is_policy:
            unscored[POLICY_RUN] += 1
            continue
        if not selection.includes(split_of(truth.condition_key())):
            unscored[OUTSIDE_SPLIT] += 1
            continue
        grace = truth.label_grace_seconds if grace_seconds is None else grace_seconds
        end = truth.remove_started_at + timedelta(seconds=grace)
        if not truth.inject_started_at <= item.incident_started_at < end:
            unscored[OUTSIDE_FAULT_INTERVAL] += 1
            continue
        by_group[item.group].append((item, _score(item, truth)))
    incident_sets = [{score.incident_id for _, score in pairs} for pairs in by_group.values()]
    common = set.intersection(*incident_sets) if incident_sets else set()
    return InvestigationReport(
        split=selection,
        grace_seconds=grace_seconds,
        groups=tuple(_group(name, pairs) for name, pairs in sorted(by_group.items())),
        same_incident_set=all(incidents == common for incidents in incident_sets),
        common_incidents=len(common),
        excluded_runs=dict(sorted(excluded.items())),
        unscored_investigations=dict(sorted(unscored.items())),
        scored=tuple(score for _, pairs in sorted(by_group.items()) for _, score in pairs),
    )
