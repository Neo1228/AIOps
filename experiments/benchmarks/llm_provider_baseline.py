#!/usr/bin/env python3
"""llm-provider 기준 측정 (ADR-0003 도입 결과, ROADMAP P0-03).

모델 별칭마다 같은 요청을 N회 보내 응답 지연(p50·p95)과 출력 일치율을 기록한다.
표준 라이브러리만 사용한다.

    python3 experiments/benchmarks/llm_provider_baseline.py --base-url http://127.0.0.1:8090 --repeat 10
"""

from __future__ import annotations

import argparse
import json
import secrets
import statistics
import time
import urllib.request
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

PROMPTS = {
    "plain": [{"role": "user", "content": "In one sentence, what does an API gateway do?"}],
    "tool": [{"role": "user", "content": "What is 1234 * 5678? Use the calculator tool."}],
}
CALCULATOR_TOOL = {
    "type": "function",
    "function": {
        "name": "calculator",
        "description": "Evaluate an arithmetic expression",
        "parameters": {
            "type": "object",
            "properties": {"expression": {"type": "string"}},
            "required": ["expression"],
        },
    },
}


def post(base_url: str, body: dict[str, Any], timeout: float) -> tuple[float, dict[str, Any]]:
    request = urllib.request.Request(
        f"{base_url}/v1/chat/completions",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    started = time.perf_counter()
    with urllib.request.urlopen(request, timeout=timeout) as response:
        payload = json.load(response)
    return (time.perf_counter() - started) * 1000, payload


def output_signature(payload: dict[str, Any]) -> str:
    """출력 비교 기준. tool_call id는 제공자가 매번 새로 발급하는 상관 ID라 제외."""
    message = payload["choices"][0]["message"]
    tool_calls = [
        {"name": call["function"]["name"], "arguments": call["function"]["arguments"]}
        for call in message.get("tool_calls") or []
    ]
    return json.dumps({"content": message.get("content"), "tool_calls": tool_calls}, sort_keys=True)


def percentile(values: list[float], q: float) -> float:
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, round(q * (len(ordered) - 1))))
    return ordered[index]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:8090")
    parser.add_argument("--models", default="aiops-chat-small,aiops-chat-large")
    parser.add_argument("--repeat", type=int, default=10)
    parser.add_argument("--timeout", type=float, default=120)
    parser.add_argument("--out-dir", type=Path, default=Path("experiments/runs"))
    args = parser.parse_args()

    run_id = f"r-{datetime.now(UTC):%Y%m%d}-{secrets.token_hex(2)}"
    run_dir = args.out_dir / run_id
    run_dir.mkdir(parents=True)
    raw = (run_dir / "llm-provider-baseline.jsonl").open("w")
    summary = []

    for model in args.models.split(","):
        for prompt_name, messages in PROMPTS.items():
            body = {"model": model, "messages": messages}
            if prompt_name == "tool":
                body["tools"] = [CALCULATOR_TOOL]
            post(args.base_url, body, args.timeout)  # 워밍업: 모델 적재 시간 제외
            latencies, signatures = [], []
            for attempt in range(args.repeat):
                latency_ms, payload = post(args.base_url, body, args.timeout)
                signature = output_signature(payload)
                latencies.append(latency_ms)
                signatures.append(signature)
                raw.write(
                    json.dumps(
                        {
                            "model": model,
                            "prompt": prompt_name,
                            "attempt": attempt,
                            "latency_ms": round(latency_ms, 1),
                            "usage": payload.get("usage"),
                            "finish_reason": payload["choices"][0].get("finish_reason"),
                            "output": json.loads(signature),
                        },
                        ensure_ascii=False,
                    )
                    + "\n"
                )
            most_common = Counter(signatures).most_common(1)[0][1]
            summary.append(
                {
                    "model": model,
                    "prompt": prompt_name,
                    "repeat": args.repeat,
                    "p50_ms": round(statistics.median(latencies), 1),
                    "p95_ms": round(percentile(latencies, 0.95), 1),
                    "max_ms": round(max(latencies), 1),
                    "identical_output_rate": round(most_common / args.repeat, 3),
                }
            )
    raw.close()
    (run_dir / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(f"run_id={run_id}")
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
