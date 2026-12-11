"""RCAEval 변환 사례에 대한 근본 원인 서비스 순위 실행기 (EXP-0114). 정답(`evaluation/`)을 읽지 않는다.

입력: `scale_rca_convert.py`가 만든 작업 디렉터리의 `metrics.csv.gz`·`traces.jsonl.gz`·`meta.json` (관측과 경보 시각뿐).
출력: 사례·방식별 순위 JSONL (`{case_id, method, mode, ranking, abstained, ...비용 필드}`). 채점은 평가기
(`python -m aiops_evaluation --rca-rankings ... --rca-labels evaluation/external/rcaeval/labels.tsv`)가 한다.

| 방식 | 내용 |
| --- | --- |
| random | 후보 서비스 무작위 순열 (시드 = 사례 id + `--seed`) |
| metric_anomaly | 서비스별 지표 전부의 로버스트 이상 점수(경보 전 중앙값·IQR 기준, 경보 뒤 최대) 최대값 순 (BARO 유형 기준선) |
| span_error | 경보 뒤 trace의 오류 span 수가 많은 서비스 순 (trace 없음·오류 span 0 = 보류) |
| span_slowdown | 경보 전 대비 평균 span 지속 시간 증가 배수가 큰 서비스 순 (trace 없음 = 보류) |
| current | 실제 코드: `Detector`(LATENCY_P95·ERROR_RATIO 표본) → `window_finding`(trace 근거) → `ranked_signatures` 원인 서명 순위 |
| current_metric_fallback | current + trace 근거 없는 경보의 서비스를 후보로 채움 (제안 수정 후보, 운영 코드 미변경) |
| current_resource | current_metric_fallback + 자원 포화 감지(cpu·mem·diskio·socket) 후보 추가 (제안 수정 후보의 시제품, 임계 배수는 train에서만 선택) |

`current`는 실제 코드 호출(Detector·window_finding·members_of·ranked_signatures)이고 DB·큐는 쓰지 않는 도메인 수준 재생이다.
데이터셋 표준 입력인 경보 시각(`meta.json: alert_time`)은 `--mode windowed`(기본)에서만 사용한다: 감지 표본 범위
`[경보 − 600 s, 경보 + 600 s]`(데이터셋 표준 창), 경보 시각 30 s 전부터의 이상만 채택. `--mode detector`는 창 안의 이상을 모두 채택(경보 전 오탐 포함).

사용: uv run --project intelligence python experiments/tools/scale_rca_run.py --out <jsonl> [--methods a,b] [--limit N]
"""

from __future__ import annotations

import argparse
import bisect
import csv
import gzip
import json
import math
import random
import resource
import statistics
import sys
import time
import uuid
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.append(str(ROOT / "intelligence" / "src"))

from incident_intelligence.evidence.adapters.otlp_trace_file import read_spans  # noqa: E402
from incident_intelligence.evidence.domain.evidence import RootCauseCandidate  # noqa: E402
from incident_intelligence.evidence.domain.trace import Span  # noqa: E402
from incident_intelligence.monitoring.domain.detection import (  # noqa: E402
    Anomaly,
    Detector,
    Sample,
    Signal,
    SignalFamily,
)
from incident_intelligence.monitoring.domain.fault_correlation import (  # noqa: E402
    AlertRef,
    JudgedAlert,
    members_of,
    ranked_signatures,
)
from incident_intelligence.monitoring.domain.window_evidence import window_finding  # noqa: E402

WORK = Path.home() / ".local/state/aiops/datasets/rcaeval-work"
STANDARD_WINDOW_S = 600
SAMPLE_STEP_S = 5  # 감시자 평가 간격 (1초 원본 표본에서 5초마다 취함)
ALERT_GRACE_S = 30
TRACE_LOOKBACK = timedelta(seconds=30)
TRACE_SETTLE = timedelta(seconds=30)  # 감지 뒤 근거 수집까지 대기 가정
RANKING_LIMIT = 10
RESOURCE_KINDS = ("cpu", "mem", "diskio", "socket")
RESOURCE_MULTIPLIER = (
    8.0  # 기본값. train 분리 스윕으로 선택 (EXP-0114 §조건), `--resource-multiplier`로 재정의
)
METHODS = (
    "random",
    "metric_anomaly",
    "span_error",
    "span_slowdown",
    "current",
    "current_metric_fallback",
    "current_resource",
)
TRACE_METHODS = {"span_error", "span_slowdown", "current", "current_metric_fallback", "current_resource"}
LATENCY_COLUMNS = ("latency-90", "latency")


@dataclass
class CaseObservations:
    case_id: str
    alert_time: int
    times: list[int]
    series: dict[str, list[float]]
    trace_path: Path | None

    @property
    def services(self) -> list[str]:
        return sorted({name.rsplit("_", 1)[0] for name in self.series})

    def column(self, service: str, kinds: Sequence[str]) -> list[float] | None:
        for kind in kinds:
            values = self.series.get(f"{service}_{kind}")
            if values is not None:
                return values
        return None


@dataclass(frozen=True)
class Outcome:
    ranking: list[str]
    abstained: bool
    alerts: int = 0
    alerts_with_candidate: int = 0
    notes: dict[str, object] = field(default_factory=dict)


def load_case(case_dir: Path) -> CaseObservations:
    meta = json.loads((case_dir / "meta.json").read_text())
    with gzip.open(case_dir / "metrics.csv.gz", "rt", encoding="utf-8") as handle:
        reader = csv.reader(handle)
        header = next(reader)
        columns: list[list[float]] = [[] for _ in header]
        for row in reader:
            for index, value in enumerate(row):
                columns[index].append(float(value) if value else math.nan)
    by_name = dict(zip(header, columns, strict=True))
    times = [int(value) for value in by_name.pop("time")]
    trace_path = case_dir / "traces.jsonl.gz"
    return CaseObservations(
        meta["case_id"], int(meta["alert_time"]), times, by_name, trace_path if trace_path.is_file() else None
    )


def window_indices(case: CaseObservations, before: int, after: int) -> range:
    low = bisect.bisect_left(case.times, case.alert_time - before)
    high = bisect.bisect_right(case.times, case.alert_time + after)
    return range(low, high)


def quantile(values: list[float], q: float) -> float:
    ordered = sorted(values)
    position = q * (len(ordered) - 1)
    low = int(math.floor(position))
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (position - low)


# --------------------------------------------------------------------------- 기준선


def run_random(case: CaseObservations, seed: int) -> Outcome:
    rng = random.Random(f"{case.case_id}:{seed}")
    order = case.services
    rng.shuffle(order)
    return Outcome(order[:RANKING_LIMIT], abstained=False)


def run_metric_anomaly(case: CaseObservations) -> Outcome:
    """경보 전 구간의 중앙값·IQR(0이면 1)로 표준화한 경보 뒤 최대 절대 편차 (BARO의 RobustScaler 방식)."""
    window = window_indices(case, STANDARD_WINDOW_S, STANDARD_WINDOW_S)
    split = bisect.bisect_left(case.times, case.alert_time)
    scores: dict[str, float] = {}
    for name, values in case.series.items():
        pre = [v for v in values[window.start : split] if not math.isnan(v)]
        post = [v for v in values[split : window.stop] if not math.isnan(v)]
        if len(pre) < 5 or not post:
            continue
        median = statistics.median(pre)
        scale = quantile(pre, 0.75) - quantile(pre, 0.25) or 1.0
        score = max(abs(v - median) for v in post) / scale
        service = name.rsplit("_", 1)[0]
        scores[service] = max(scores.get(service, 0.0), score)
    ranking = sorted(scores, key=lambda service: (-scores[service], service))
    return Outcome(ranking[:RANKING_LIMIT], abstained=not ranking)


class TraceStore:
    """span 목록 → trace별 span, 진입 시각순 (`TraceWindowSource`와 같은 의미: 진입 시각이 구간 안인 trace)."""

    def __init__(self, spans: list[Span]) -> None:
        by_trace: dict[str, list[Span]] = defaultdict(list)
        for span in spans:
            by_trace[span.trace_id].append(span)
        entries = sorted(((min(s.start_ns for s in group), tid) for tid, group in by_trace.items()))
        self._starts = [start for start, _ in entries]
        self._ids = [tid for _, tid in entries]
        self.by_trace = by_trace
        self.span_count = len(spans)

    def between(self, start: datetime, end: datetime) -> list[list[Span]]:
        low = bisect.bisect_left(self._starts, int(start.timestamp() * 1e9))
        high = bisect.bisect_right(self._starts, int(end.timestamp() * 1e9))
        return [self.by_trace[tid] for tid in self._ids[low:high]]


def load_traces(case: CaseObservations, perturb: dict[str, float], rng: random.Random) -> TraceStore | None:
    if case.trace_path is None:
        return None
    spans = list(read_spans(case.trace_path))
    drop_traces = perturb.get("drop_traces", 0.0)
    if drop_traces:
        keep = {tid for tid in {s.trace_id for s in spans} if rng.random() >= drop_traces}
        spans = [s for s in spans if s.trace_id in keep]
    drop_spans = perturb.get("drop_spans", 0.0)
    if drop_spans:
        spans = [s for s in spans if rng.random() >= drop_spans]
    return TraceStore(spans)


def run_span_error(case: CaseObservations, store: TraceStore | None) -> Outcome:
    if store is None:
        return Outcome([], abstained=True, notes={"reason": "no_traces"})
    counts: Counter[str] = Counter()
    start = case.alert_time * 10**9
    for spans in store.by_trace.values():
        counts.update(s.service for s in spans if s.is_error and s.start_ns >= start)
    ranking = [service for service, _ in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))]
    return Outcome(
        ranking[:RANKING_LIMIT], abstained=not ranking, notes={"reason": None if ranking else "no_error_span"}
    )


def run_span_slowdown(case: CaseObservations, store: TraceStore | None) -> Outcome:
    if store is None:
        return Outcome([], abstained=True, notes={"reason": "no_traces"})
    boundary = case.alert_time * 10**9
    pre: dict[str, list[int]] = defaultdict(list)
    post: dict[str, list[int]] = defaultdict(list)
    for spans in store.by_trace.values():
        for span in spans:
            (post if span.start_ns >= boundary else pre)[span.service].append(span.duration_ns)
    ratios = {
        service: statistics.fmean(post[service]) / max(statistics.fmean(pre[service]), 1.0)
        for service in post
        if len(pre.get(service, ())) >= 5 and len(post[service]) >= 5
    }
    ranking = sorted(ratios, key=lambda service: (-ratios[service], service))
    return Outcome(ranking[:RANKING_LIMIT], abstained=not ranking)


# --------------------------------------------------------------------------- 현재 로직 재생


def to_datetime(epoch: int) -> datetime:
    return datetime.fromtimestamp(epoch, UTC)


def metric_samples(case: CaseObservations, indices: range) -> list[Sample]:
    samples: list[Sample] = []
    positions = [i for i in indices if (case.times[i] - case.alert_time) % SAMPLE_STEP_S == 0]
    for service in case.services:
        latency = case.column(service, LATENCY_COLUMNS)
        errors = case.column(service, ("error",))
        for position in positions:
            at = to_datetime(case.times[position])
            if latency is not None:
                samples.append(Sample(Signal.LATENCY_P95, service, at, latency[position]))
            if errors is not None:
                samples.append(Sample(Signal.ERROR_RATIO, service, at, errors[position]))
    return samples


@dataclass(frozen=True)
class ResourceAnomaly:
    service: str
    kind: str
    onset: datetime
    detected_at: datetime
    value: float


def detect_resources(case: CaseObservations, indices: range, multiplier: float) -> list[ResourceAnomaly]:
    """자원 포화 감지 시제품: `Detector`와 같은 기준(최근 20 표본 중앙값, 연속 2 표본, 정상 2 표본 해제)에 IQR 배수 임계."""
    positions = [i for i in indices if (case.times[i] - case.alert_time) % SAMPLE_STEP_S == 0]
    found: list[ResourceAnomaly] = []
    for service in case.services:
        for kind in RESOURCE_KINDS:
            values = case.series.get(f"{service}_{kind}")
            if values is None:
                continue
            baseline: list[float] = []
            streak: list[int] = []
            firing = False
            normal = 0
            for position in positions:
                value = values[position]
                if math.isnan(value):
                    streak.clear()
                    continue
                if len(baseline) < 4:
                    baseline.append(value)
                    continue
                recent = baseline[-20:]
                center = statistics.median(recent)
                spread = max(quantile(recent, 0.75) - quantile(recent, 0.25), 0.1 * abs(center), 1e-3)
                if value - center < multiplier * spread:
                    streak.clear()
                    baseline.append(value)
                    normal += 1
                    if firing and normal >= 2:
                        firing = False
                    continue
                normal = 0
                if firing:
                    continue
                streak.append(position)
                if len(streak) >= 2:
                    firing = True
                    found.append(
                        ResourceAnomaly(
                            service,
                            kind,
                            to_datetime(case.times[streak[0]]),
                            to_datetime(case.times[position]),
                            max(values[p] for p in streak),
                        )
                    )
    return found


def judged_alert(anomaly: Anomaly, store: TraceStore | None) -> tuple[JudgedAlert, bool]:
    family = anomaly.signal.family
    candidate: RootCauseCandidate | None = None
    path: frozenset[str] = frozenset()
    if store is not None:
        traces = store.between(anomaly.onset - TRACE_LOOKBACK, anomaly.detected_at + TRACE_SETTLE)
        threshold = anomaly.threshold if family is SignalFamily.LATENCY else None
        found = window_finding(family, anomaly.service, traces, threshold)
        if found is not None:
            candidate = found.finding.candidate
            path = frozenset(step.service for step in found.finding.path)
    return alert_row(
        anomaly.signal.value,
        anomaly.alert_key,
        anomaly.service,
        anomaly.onset,
        anomaly.detected_at,
        anomaly.threshold,
        candidate,
        path,
    ), candidate is not None


def alert_row(
    signal: str,
    alert_key: str,
    service: str,
    onset: datetime,
    detected_at: datetime,
    threshold: float | None,
    candidate: RootCauseCandidate | None,
    path: frozenset[str] = frozenset(),
) -> JudgedAlert:
    ref = AlertRef(alert_key, signal, service, onset, threshold, candidate.key if candidate else None)
    incident_id = uuid.uuid5(uuid.NAMESPACE_URL, candidate.key) if candidate else None
    return JudgedAlert(
        alert=ref,
        group_key=f"{signal}:{service}",
        judged_at=detected_at + TRACE_SETTLE,
        incident_id=incident_id,
        incident_detected_at=detected_at if candidate else None,
        path_services=path,
    )


def run_current(
    case: CaseObservations,
    store: TraceStore | None,
    mode: str,
    variant: str,
    perturb: dict[str, float],
) -> Outcome:
    indices = window_indices(case, STANDARD_WINDOW_S, STANDARD_WINDOW_S)
    samples = metric_samples(case, indices)
    anomalies = Detector().observe_all(samples)
    cutoff = to_datetime(case.alert_time - ALERT_GRACE_S)
    if mode == "windowed":
        anomalies = [a for a in anomalies if a.onset >= cutoff]
    rows: list[JudgedAlert] = []
    with_candidate = 0
    for anomaly in anomalies:
        row, has_candidate = judged_alert(anomaly, store)
        if not has_candidate and variant != "current":
            fallback = RootCauseCandidate(
                anomaly.service,
                f"metric {anomaly.signal.value}",
                "latency" if anomaly.family is SignalFamily.LATENCY else "http_500",
            )
            row = alert_row(
                anomaly.signal.value,
                anomaly.alert_key,
                anomaly.service,
                anomaly.onset,
                anomaly.detected_at,
                anomaly.threshold,
                fallback,
            )
        rows.append(row)
        with_candidate += int(has_candidate)
    if variant == "current_resource":
        for resource_anomaly in detect_resources(case, indices, RESOURCE_MULTIPLIER):
            if mode == "windowed" and resource_anomaly.onset < cutoff:
                continue
            candidate = RootCauseCandidate(
                resource_anomaly.service, f"resource {resource_anomaly.kind}", "saturation"
            )
            rows.append(
                alert_row(
                    f"RESOURCE_{resource_anomaly.kind.upper()}",
                    f"RESOURCE_{resource_anomaly.kind.upper()}:{resource_anomaly.service}@{resource_anomaly.onset.isoformat()}",
                    resource_anomaly.service,
                    resource_anomaly.onset,
                    resource_anomaly.detected_at,
                    None,
                    candidate,
                )
            )
    ranked = ranked_signatures(members_of(rows))
    services: list[str] = []
    for signature in ranked:
        service = signature.split(" ", 1)[0]
        if service not in services:
            services.append(service)
    return Outcome(
        services[:RANKING_LIMIT],
        abstained=not services,
        alerts=len(rows),
        alerts_with_candidate=with_candidate,
        notes={"prealert_alerts": sum(1 for a in anomalies if a.onset < cutoff)},
    )


# --------------------------------------------------------------------------- 실행


def perturb_metrics(case: CaseObservations, perturb: dict[str, float], rng: random.Random) -> None:
    nan_rows = perturb.get("nan_metrics", 0.0)
    if nan_rows:
        for values in case.series.values():
            for index in range(len(values)):
                if rng.random() < nan_rows:
                    values[index] = math.nan
    drop_columns = perturb.get("drop_columns", 0.0)
    if drop_columns:
        for name in [n for n in case.series if rng.random() < drop_columns]:
            del case.series[name]


def peak_rss_kib() -> int:
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return peak // 1024 if sys.platform == "darwin" else peak


def run_case(
    case_dir: Path, methods: Sequence[str], mode: str, seed: int, perturb: dict[str, float]
) -> list[dict[str, object]]:
    rng = random.Random(f"{case_dir.name}:{seed}:perturb")
    started, cpu_started = time.perf_counter(), time.process_time()
    case = load_case(case_dir)
    perturb_metrics(case, perturb, rng)
    metrics_ms = (time.perf_counter() - started) * 1000
    metrics_cpu_ms = (time.process_time() - cpu_started) * 1000
    needs_traces = any(m in TRACE_METHODS for m in methods)
    traces_started, traces_cpu_started = time.perf_counter(), time.process_time()
    store: TraceStore | None = None
    trace_error: str | None = None
    if needs_traces:
        try:
            store = load_traces(case, perturb, rng)
        except Exception as error:  # 손상 입력: 방식별로 보류 처리하되 오류 기록
            trace_error = f"{type(error).__name__}: {error}"
    traces_ms = (time.perf_counter() - traces_started) * 1000
    traces_cpu_ms = (time.process_time() - traces_cpu_started) * 1000
    records: list[dict[str, object]] = []
    for method in methods:
        wall = time.perf_counter()
        cpu = time.process_time()
        error: str | None = trace_error if method in TRACE_METHODS else None
        try:
            if method == "random":
                outcome = run_random(case, seed)
            elif method == "metric_anomaly":
                outcome = run_metric_anomaly(case)
            elif method == "span_error":
                outcome = run_span_error(case, store)
            elif method == "span_slowdown":
                outcome = run_span_slowdown(case, store)
            else:
                outcome = run_current(case, store, mode, method, perturb)
        except Exception as exc:
            outcome = Outcome([], abstained=True)
            error = f"{type(exc).__name__}: {exc}"
        analyze_ms = (time.perf_counter() - wall) * 1000
        cpu_ms = (time.process_time() - cpu) * 1000
        load_ms = metrics_ms + (traces_ms if method in TRACE_METHODS else 0.0)
        records.append(
            {
                "case_id": case.case_id,
                "method": method,
                "mode": mode,
                "ranking": outcome.ranking,
                "abstained": outcome.abstained,
                "candidates": len(case.services),
                "alerts": outcome.alerts,
                "alerts_with_candidate": outcome.alerts_with_candidate,
                "notes": outcome.notes,
                "spans": store.span_count if store is not None and method in TRACE_METHODS else 0,
                "load_ms": round(load_ms, 3),
                "analyze_ms": round(analyze_ms, 3),
                "total_ms": round(load_ms + analyze_ms, 3),
                "cpu_ms": round(
                    cpu_ms + metrics_cpu_ms + (traces_cpu_ms if method in TRACE_METHODS else 0.0), 3
                ),
                "peak_rss_kib": peak_rss_kib(),
                "error": error,
            }
        )
    return records


def parse_perturb(items: Sequence[str]) -> dict[str, float]:
    result: dict[str, float] = {}
    for item in items:
        name, _, value = item.partition("=")
        result[name] = float(value)
    return result


def main(argv: Sequence[str] | None = None, work: Path = WORK) -> int:
    global RESOURCE_MULTIPLIER
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--methods", default=",".join(METHODS))
    parser.add_argument("--mode", choices=("windowed", "detector"), default="windowed")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--cases", help="쉼표 구분 case_id (기본: 작업 디렉터리 전체)")
    parser.add_argument("--case-list", type=Path, help="case_id 줄 목록 파일")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--perturb", action="append", default=[], help="drop_traces=0.5 등 (반복 가능)")
    parser.add_argument("--work", type=Path, default=work)
    parser.add_argument("--resource-multiplier", type=float, default=RESOURCE_MULTIPLIER)
    args = parser.parse_args(argv)
    RESOURCE_MULTIPLIER = args.resource_multiplier
    methods = args.methods.split(",")
    unknown = [m for m in methods if m not in METHODS]
    if unknown:
        parser.error(f"unknown methods {unknown}")
    if args.cases:
        ids = args.cases.split(",")
    elif args.case_list:
        ids = [line.strip() for line in args.case_list.read_text().splitlines() if line.strip()]
    else:
        ids = sorted(p.name for p in args.work.iterdir() if (p / "meta.json").is_file())
    if args.limit:
        ids = ids[: args.limit]
    perturb = parse_perturb(args.perturb)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", encoding="utf-8") as handle:
        for number, case_id in enumerate(ids, start=1):
            for record in run_case(args.work / case_id, methods, args.mode, args.seed, perturb):
                handle.write(json.dumps(record, ensure_ascii=False) + "\n")
            handle.flush()
            if number % 25 == 0:
                print(f"ran {number}/{len(ids)}", file=sys.stderr)
    print(f"cases={len(ids)} out={args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
