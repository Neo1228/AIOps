"""LLM 재순위 시험 + 결정 규칙 대조 (EXP-0114). 호출 수 상한을 코드에서 강제한다.

후보 = `metric_anomaly` 순위 상위 N 서비스. 서비스마다 관측만으로 만든 근거 요약(가장 이탈한 지표 3개의 로버스트 z 점수와
경보 시각 대비 이탈 시작 시각)을 만든다. 정답·원인 서비스·결함 이름은 입력 어디에도 없다 (작업 디렉터리는 사례 id만 가짐).
방식:
  - `onset_order`  결정 규칙: 후보를 이탈 시작이 이른 순으로 (동률 z 큰 순). LLM 없음
  - `llm_rerank`   LLM: 같은 요약을 주고 원인 서비스 순위를 JSON으로 받음 (온도 0, 1호출/사례)
키는 `.env`의 `LLM_PROVIDER_OPENAI_API_KEY`에서만 읽고 출력·기록하지 않는다.

사용: uv run --project intelligence python experiments/tools/scale_rca_llm.py --cases-file <id 목록> --max-calls 100 --out <jsonl>
"""

from __future__ import annotations

import argparse
import json
import math
import statistics
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent))
import scale_rca_run as run  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
MODEL = "gpt-4o-mini"
ENDPOINT = "https://api.openai.com/v1/chat/completions"
CANDIDATES = 8
Z_ONSET = 5.0
SYSTEM_PROMPT = (
    "You are an SRE assistant. Given per-service anomaly evidence from a microservice incident, rank the services "
    "most likely to be the ROOT CAUSE (not merely affected). Services that deviate earlier than others, and resource "
    'indicators (cpu, mem, diskio, socket) are often closer to the cause. Reply with JSON {"ranking": [service names]} '
    "using only the listed service names, most likely first."
)


def api_key() -> str:
    for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
        if line.startswith("LLM_PROVIDER_OPENAI_API_KEY="):
            return line.split("=", 1)[1].strip()
    raise SystemExit("LLM_PROVIDER_OPENAI_API_KEY not found")


def robust_scores(case: run.CaseObservations) -> dict[str, list[tuple[float, str, float | None]]]:
    """서비스 → [(z, 지표 이름, 이탈 시작 − 경보 시각 초 | None)] 내림차순."""
    window = run.window_indices(case, run.STANDARD_WINDOW_S, run.STANDARD_WINDOW_S)
    split = run.bisect.bisect_left(case.times, case.alert_time)
    found: dict[str, list[tuple[float, str, float | None]]] = {}
    for name, values in case.series.items():
        pre = [v for v in values[window.start : split] if not math.isnan(v)]
        if len(pre) < 5:
            continue
        median = statistics.median(pre)
        scale = run.quantile(pre, 0.75) - run.quantile(pre, 0.25) or 1.0
        deviations = [
            (abs(v - median) / scale if not math.isnan(v) else 0.0) for v in values[split : window.stop]
        ]
        if not deviations:
            continue
        peak = max(deviations)
        start = next((i for i, d in enumerate(deviations) if d >= Z_ONSET), None)
        onset = float(case.times[split + start] - case.alert_time) if start is not None else None
        found.setdefault(name.rsplit("_", 1)[0], []).append((peak, name, onset))
    for entries in found.values():
        entries.sort(key=lambda e: -e[0])
    return found


def evidence_of(
    case: run.CaseObservations,
) -> tuple[list[str], dict[str, str], dict[str, tuple[float, float]]]:
    scores = robust_scores(case)
    ranked = sorted(scores, key=lambda s: (-scores[s][0][0], s))[:CANDIDATES]
    lines: dict[str, str] = {}
    keys: dict[str, tuple[float, float]] = {}
    for service in ranked:
        top = scores[service][:3]
        lines[service] = "; ".join(
            f"{name.removeprefix(service + '_')} z={min(z, 9999):.0f} onset={'none' if onset is None else f'{onset:+.0f}s'}"
            for z, name, onset in top
        )
        onsets = [o for z, _, o in scores[service] if o is not None and z >= Z_ONSET]
        keys[service] = (min(onsets) if onsets else math.inf, -top[0][0])
    return ranked, lines, keys


def ask(key: str, ranked: list[str], lines: dict[str, str]) -> tuple[list[str], dict[str, int], float]:
    body = {
        "model": MODEL,
        "temperature": 0,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "user",
                "content": "Services (alert at t=0):\n" + "\n".join(f"- {s}: {lines[s]}" for s in ranked),
            },
        ],
    }
    request = urllib.request.Request(
        ENDPOINT,
        data=json.dumps(body).encode(),
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
    )
    started = time.perf_counter()
    with urllib.request.urlopen(request, timeout=60) as response:
        payload = json.load(response)
    elapsed = (time.perf_counter() - started) * 1000
    content = json.loads(payload["choices"][0]["message"]["content"])
    answer = [s for s in content.get("ranking", []) if isinstance(s, str) and s in ranked]
    return answer, payload["usage"], elapsed


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases-file", type=Path, required=True)
    parser.add_argument("--max-calls", type=int, default=100)
    parser.add_argument("--repeat", type=int, default=1, help="사례당 호출 반복 (안정성)")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--dry-run", action="store_true", help="호출 없이 결정 규칙만")
    args = parser.parse_args()
    ids = [line.strip() for line in args.cases_file.read_text().splitlines() if line.strip()]
    key = "" if args.dry_run else api_key()
    calls = 0
    with args.out.open("w", encoding="utf-8") as handle:
        for case_id in ids:
            started = time.perf_counter()
            case = run.load_case(run.WORK / case_id)
            ranked, lines, onset_keys = evidence_of(case)
            prepare_ms = (time.perf_counter() - started) * 1000
            onset_rank = sorted(ranked, key=lambda s: (onset_keys[s], s))
            base = {"case_id": case_id, "mode": "windowed", "candidates": len(ranked)}
            handle.write(
                json.dumps(
                    {
                        **base,
                        "method": "onset_order",
                        "ranking": onset_rank,
                        "abstained": not ranked,
                        "total_ms": round(prepare_ms, 3),
                        "cpu_ms": round(prepare_ms, 3),
                        "error": None,
                    }
                )
                + "\n"
            )
            handle.write(
                json.dumps(
                    {
                        **base,
                        "method": "metric_top8",
                        "ranking": ranked,
                        "abstained": not ranked,
                        "total_ms": round(prepare_ms, 3),
                        "cpu_ms": round(prepare_ms, 3),
                        "error": None,
                    }
                )
                + "\n"
            )
            if args.dry_run or not ranked:
                continue
            for attempt in range(args.repeat):
                if calls >= args.max_calls:
                    print(f"call cap {args.max_calls} reached", file=sys.stderr)
                    return 0
                calls += 1
                error = None
                try:
                    answer, usage, elapsed = ask(key, ranked, lines)
                except (urllib.error.URLError, TimeoutError, KeyError, json.JSONDecodeError) as exc:
                    answer, usage, elapsed, error = [], {}, 0.0, f"{type(exc).__name__}"
                answer += [s for s in ranked if s not in answer]
                handle.write(
                    json.dumps(
                        {
                            **base,
                            "method": "llm_rerank",
                            "attempt": attempt,
                            "ranking": answer if not error else [],
                            "abstained": bool(error),
                            "total_ms": round(prepare_ms + elapsed, 3),
                            "cpu_ms": round(prepare_ms, 3),
                            "prompt_tokens": usage.get("prompt_tokens"),
                            "completion_tokens": usage.get("completion_tokens"),
                            "error": error,
                        }
                    )
                    + "\n"
                )
                handle.flush()
    print(f"calls={calls}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
