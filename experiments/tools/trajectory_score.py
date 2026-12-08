"""에이전트 도구 궤적 채점: `tool_call_probe.py`가 만든 `tool-quality-*.json` 집계.

사용:
    python3 experiments/tools/trajectory_score.py experiments/runs/tool-quality-*.json
    python3 experiments/tools/trajectory_score.py --out experiments/runs/tool-score.json

입력은 여러 파일을 받는다. 파일마다 `results` 배열의 요청 단위 결과를 하나로 모아
사건(case)별 지표와 전체 점수를 만든다.

지표 정의:
- 정확도(correctness): `check_ok`가 true인 요청 비율. 값이 없는 요청은 분모에서 제외.
- 도구 준수(adherence): `tools_ok`가 true인 요청 비율. 값이 없는 요청은 분모에서 제외.
- 도구 호출 수(tool calls): 요청별 `tool_calls` 길이의 합. 기대 도구 목록은
  도구 집합만 표현하므로 정당한 반복 호출과 중복 호출을 구분할 수 없다.
- 지연(latency): `latency_ms`의 p50·p95 (nearest-rank).

전체 점수 = 0.65 * 정확도 + 0.35 * 도구 준수.
정확도나 도구 준수 표본이 하나도 없으면 전체 점수는 내지 않는다(None).

개념 참고: Mastra/LangGraph 평가 하네스(사건별 지표 + 가중 전체 점수, 도구 궤적).
  소스 코드를 복사하지 않았다. 이 파일의 구현·점수식은 이 저장소 실험에 맞춘 자체 코드다.
"""

from __future__ import annotations

import argparse
import glob
import json
import math
import sys
from collections import Counter
from collections.abc import Iterable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

WEIGHTS = {"correctness": 0.65, "adherence": 0.35}
DEFAULT_INPUTS = ["experiments/runs/tool-quality-*.json"]


def resolve_inputs(patterns: Sequence[str]) -> list[Path]:
    """glob 패턴과 직접 경로를 펼치고 중복을 제거한다. 매칭이 없으면 빈 목록."""
    paths: list[Path] = []
    for pattern in patterns:
        matches = [Path(item) for item in sorted(glob.glob(pattern, recursive=True))]
        if not matches and Path(pattern).is_file():
            matches = [Path(pattern)]
        for match in matches:
            if match not in paths:
                paths.append(match)
    return paths


def load_documents(paths: Iterable[Path]) -> list[Any]:
    documents: list[Any] = []
    for path in paths:
        documents.append(json.loads(path.read_text(encoding="utf-8")))
    return documents


def excess_tool_calls(tool_calls: Any, expected_calls: Any) -> int | None:
    """기대 호출 횟수를 넘긴 호출 수. 기대 횟수 정보가 없으면 None."""
    if not isinstance(expected_calls, dict):
        return None
    actual = Counter(str(name) for name in tool_calls) if isinstance(tool_calls, list) else Counter()
    extra = 0
    for name, expected in expected_calls.items():
        if isinstance(expected, int) and not isinstance(expected, bool) and expected >= 0:
            extra += max(0, actual.get(str(name), 0) - expected)
    return extra


def percentile(values: Sequence[float], percent: float) -> float | None:
    """nearest-rank 백분위수. 값이 없으면 None."""
    if not values:
        return None
    ordered = sorted(float(value) for value in values)
    rank = math.ceil(percent / 100 * len(ordered))
    index = min(max(rank, 1), len(ordered)) - 1
    return round(ordered[index], 1)


def _rate(values: Iterable[bool]) -> tuple[float | None, int]:
    samples = list(values)
    if not samples:
        return None, 0
    return round(sum(1 for value in samples if value) / len(samples), 4), len(samples)


def _case_row(case: str, results: Sequence[dict[str, Any]]) -> tuple[dict[str, Any], list[float]]:
    correctness: list[bool] = []
    adherence: list[bool] = []
    latencies: list[float] = []
    calls = 0
    excess_calls = 0
    expected_calls_samples = 0
    for result in results:
        check_ok = result.get("check_ok")
        if isinstance(check_ok, bool):
            correctness.append(check_ok)
        tools_ok = result.get("tools_ok")
        if isinstance(tools_ok, bool):
            adherence.append(tools_ok)
        latency = result.get("latency_ms")
        if isinstance(latency, int | float) and not isinstance(latency, bool) and latency >= 0:
            latencies.append(float(latency))
        tool_calls = result.get("tool_calls")
        if isinstance(tool_calls, list):
            calls += len(tool_calls)
        excess = excess_tool_calls(tool_calls, result.get("expected_calls"))
        if excess is not None:
            excess_calls += excess
            expected_calls_samples += 1
    correctness_rate, correctness_samples = _rate(correctness)
    adherence_rate, adherence_samples = _rate(adherence)
    row = {
        "case": case,
        "requests": len(results),
        "correctness": correctness_rate,
        "correctness_samples": correctness_samples,
        "adherence": adherence_rate,
        "adherence_samples": adherence_samples,
        "tool_calls": calls,
        "excess_calls": excess_calls,
        "expected_calls_samples": expected_calls_samples,
        "latency_p50_ms": percentile(latencies, 50),
        "latency_p95_ms": percentile(latencies, 95),
        "latency_samples": len(latencies),
    }
    return row, latencies


def _overall(rows: Sequence[dict[str, Any]], latencies: Sequence[float]) -> dict[str, Any]:
    correctness_total = sum(row["correctness_samples"] for row in rows)
    correctness_pass = sum(round((row["correctness"] or 0.0) * row["correctness_samples"]) for row in rows)
    adherence_total = sum(row["adherence_samples"] for row in rows)
    adherence_pass = sum(round((row["adherence"] or 0.0) * row["adherence_samples"]) for row in rows)
    calls = sum(row["tool_calls"] for row in rows)
    expected_calls_samples = sum(row["expected_calls_samples"] for row in rows)
    excess_calls = (
        sum(row["excess_calls"] for row in rows)
        if expected_calls_samples == sum(row["requests"] for row in rows)
        else None
    )

    correctness = round(correctness_pass / correctness_total, 4) if correctness_total else None
    adherence = round(adherence_pass / adherence_total, 4) if adherence_total else None
    components: dict[str, float] = {}
    if correctness is not None:
        components["correctness"] = correctness
    if adherence is not None:
        components["adherence"] = adherence
    weight_total = sum(WEIGHTS[name] for name in components)
    score = (
        round(sum(WEIGHTS[name] * value for name, value in components.items()) / weight_total, 4)
        if correctness is not None and adherence is not None
        else None
    )
    return {
        "requests": sum(row["requests"] for row in rows),
        "correctness": correctness,
        "correctness_samples": correctness_total,
        "adherence": adherence,
        "adherence_samples": adherence_total,
        "tool_calls": calls,
        "excess_calls": excess_calls,
        "expected_calls_samples": expected_calls_samples,
        "score": score,
        "weights": dict(WEIGHTS),
        "effective_weights": {name: round(WEIGHTS[name] / weight_total, 4) for name in components},
        "latency_p50_ms": percentile(latencies, 50),
        "latency_p95_ms": percentile(latencies, 95),
        "latency_samples": len(latencies),
    }


def score_documents(documents: Iterable[Any], sources: Sequence[Path] = ()) -> dict[str, Any]:
    """로드한 JSON 문서들을 채점한다. 문서는 dict(`results` 포함) 또는 결과 배열."""
    grouped: dict[str, list[dict[str, Any]]] = {}
    for document in documents:
        if isinstance(document, list):
            results = document
        elif isinstance(document, dict):
            results = document.get("results")
        else:
            results = None
        if not isinstance(results, list):
            continue
        for result in results:
            if not isinstance(result, dict):
                continue
            case = str(result.get("case") or "unknown")
            grouped.setdefault(case, []).append(result)
    rows: list[dict[str, Any]] = []
    latencies: list[float] = []
    for case, results in grouped.items():
        row, case_latencies = _case_row(case, results)
        rows.append(row)
        latencies.extend(case_latencies)
    return {
        "sources": [str(path) for path in sources],
        "cases": rows,
        "overall": _overall(rows, latencies),
    }


def _percent(value: float | None) -> str:
    return "n/a" if value is None else f"{value * 100:.1f}%"


def _number(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.1f}"


def render_markdown(score: dict[str, Any]) -> str:
    lines = [
        "| case | requests | correctness | adherence | calls | p50 ms | p95 ms |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for row in score["cases"]:
        lines.append(
            f"| {row['case']} | {row['requests']} | {_percent(row['correctness'])} | "
            f"{_percent(row['adherence'])} | {row['tool_calls']} | "
            f"{_number(row['latency_p50_ms'])} | {_number(row['latency_p95_ms'])} |"
        )
    overall = score["overall"]
    lines.append(
        f"| **overall** | {overall['requests']} | {_percent(overall['correctness'])} | "
        f"{_percent(overall['adherence'])} | {overall['tool_calls']} | "
        f"{_number(overall['latency_p50_ms'])} | {_number(overall['latency_p95_ms'])} |"
    )
    score_text = "n/a" if overall["score"] is None else f"{overall['score']:.4f}"
    lines.append("")
    lines.append(f"Overall score: {score_text} (correctness 0.65, adherence 0.35; needs both samples)")
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "inputs",
        nargs="*",
        help=f"tool-quality JSON 경로 또는 glob (기본: {' '.join(DEFAULT_INPUTS)})",
    )
    parser.add_argument("--out", type=Path, help="점수 JSON 저장 경로 (선택)")
    args = parser.parse_args(argv)

    paths = resolve_inputs(args.inputs or DEFAULT_INPUTS)
    if not paths:
        print("입력 파일 없음: tool-quality JSON 경로나 glob을 지정한다", file=sys.stderr)
        return 2
    try:
        documents = load_documents(paths)
    except (OSError, json.JSONDecodeError) as error:
        print(f"입력 읽기 실패: {error}", file=sys.stderr)
        return 1

    score = score_documents(documents, paths)
    score["scored_at"] = datetime.now(UTC).isoformat()
    print(render_markdown(score))
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(score, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
