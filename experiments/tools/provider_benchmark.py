"""LLM 제공자 비교 벤치마크: 고정 프롬프트로 지연·토큰·형식 준수율 측정.

llm-provider의 OpenAI 호환 경로(`/v1/chat/completions`)만 사용한다. 모델 별칭으로 제공자를 선택한다.

사용:
    python3 experiments/tools/provider_benchmark.py --model aiops-chat-small --runs 5 \
        --out experiments/runs/provider-openai-small.json
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import time
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

BASE_URL = "http://127.0.0.1:8090"
MAX_TOKENS = 128

PROMPTS: list[dict[str, Any]] = [
    {
        "id": "exact-word",
        "text": "Reply with only the word PONG. No punctuation, no explanation.",
        "check": lambda text: text.strip().upper() == "PONG",
    },
    {
        "id": "json-object",
        "text": 'Return exactly this JSON object and nothing else: {"status":"ok","count":3}',
        "check": lambda text: _json_matches(text, {"status": "ok", "count": 3}),
    },
    {
        "id": "arithmetic",
        "text": "What is 17 * 23? Answer with only the number.",
        "check": lambda text: text.strip().rstrip(".") == "391",
    },
    {
        "id": "korean-one-word",
        "text": "대한민국의 수도는? 한 단어로만 답하세요.",
        "check": lambda text: "서울" in text,
    },
    {
        "id": "three-colors",
        "text": "List exactly three colors separated by commas. No other text.",
        "check": lambda text: len([part for part in text.strip().split(",") if part.strip()]) == 3,
    },
    {
        "id": "sentiment-label",
        "text": "Classify the sentiment as POSITIVE or NEGATIVE. Answer with only the label: 'I love this'",
        "check": lambda text: text.strip().upper().startswith("POSITIVE"),
    },
    {
        "id": "digits-only",
        "text": "Output only the digits from this text, no spaces: a1b2c3",
        "check": lambda text: "".join(ch for ch in text if ch.isdigit()) == "123",
    },
    {
        "id": "count-to-20",
        "text": "Count from 1 to 20 separated by single spaces. No other text.",
        "check": lambda text: (
            [part for part in text.split() if part.isdigit()] == [str(number) for number in range(1, 21)]
        ),
    },
]


def _json_matches(text: str, expected: dict[str, Any]) -> bool:
    try:
        return json.loads(text.strip()) == expected
    except (json.JSONDecodeError, AttributeError):
        return False


def call(base_url: str, model: str, prompt: str) -> dict[str, Any]:
    body = json.dumps(
        {
            "model": model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0,
            "max_tokens": MAX_TOKENS,
        }
    ).encode("utf-8")
    request = urllib.request.Request(
        base_url.rstrip("/") + "/v1/chat/completions",
        data=body,
        headers={"Content-Type": "application/json"},
    )
    started = time.monotonic()
    try:
        with urllib.request.urlopen(request, timeout=60) as response:  # noqa: S310 (로컬)
            payload = json.loads(response.read().decode("utf-8"))
    except Exception as error:  # noqa: BLE001 - 실패도 측정 결과
        return {
            "ok": False,
            "latency_ms": round((time.monotonic() - started) * 1000, 1),
            "error": type(error).__name__,
            "error_detail": str(error)[:200],
            "content": "",
        }
    latency = round((time.monotonic() - started) * 1000, 1)
    content = payload.get("choices", [{}])[0].get("message", {}).get("content") or ""
    usage = payload.get("usage") or {}
    return {
        "ok": True,
        "latency_ms": latency,
        "content": content,
        "prompt_tokens": usage.get("prompt_tokens"),
        "completion_tokens": usage.get("completion_tokens"),
    }


def percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    if not ordered:
        return 0.0
    index = min(len(ordered) - 1, int(len(ordered) * fraction))
    return round(ordered[index], 1)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", required=True, help="llm-provider 별칭")
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("--concurrency", type=int, default=1, help="동시 요청 수")
    parser.add_argument("--base-url", default=BASE_URL)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()

    jobs = [(run + 1, prompt) for run in range(args.runs) for prompt in PROMPTS]
    started = time.monotonic()

    def execute(job: tuple[int, dict[str, Any]]) -> dict[str, Any]:
        run, prompt = job
        outcome = call(args.base_url, args.model, prompt["text"])
        check = outcome.pop("ok") and bool(prompt["check"](outcome.get("content", "")))
        return {
            "run": run,
            "prompt": prompt["id"],
            "check_ok": check,
            **outcome,
            "content": (outcome.get("content") or "")[:200],
        }

    with concurrent.futures.ThreadPoolExecutor(max_workers=args.concurrency) as pool:
        results = list(pool.map(execute, jobs))
    wall_seconds = round(time.monotonic() - started, 2)

    latencies = [item["latency_ms"] for item in results if "error" not in item]
    prompt_tokens = sum(item.get("prompt_tokens") or 0 for item in results)
    completion_tokens = sum(item.get("completion_tokens") or 0 for item in results)
    summary = {
        "concurrency": args.concurrency,
        "wall_seconds": wall_seconds,
        "requests_per_second": round(len(results) / wall_seconds, 2) if wall_seconds else 0.0,
        "model": args.model,
        "requests": len(results),
        "errors": sum(1 for item in results if "error" in item),
        "check_pass": sum(1 for item in results if item["check_ok"]),
        "check_pass_rate": round(sum(1 for item in results if item["check_ok"]) / len(results), 4),
        "latency_p50_ms": percentile(latencies, 0.50),
        "latency_p95_ms": percentile(latencies, 0.95),
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "total_tokens": prompt_tokens + completion_tokens,
    }
    document = {
        "started_at": datetime.now(UTC).isoformat(),
        "runs_per_prompt": args.runs,
        "concurrency": args.concurrency,
        "summary": summary,
        "results": results,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(document, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
