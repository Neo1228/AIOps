#!/usr/bin/env python3
"""llm-provider 기준 측정 (ADR-0003 도입 결과, ROADMAP P0-03).

모델 별칭마다 같은 요청을 N회 보내 응답 지연(p50·p95), 출력 일치율, 툴 호출 성공률을 기록한다.
툴 호출 성공: calculator 호출 + 인자 expression의 계산값이 기대값과 일치.
표준 라이브러리만 사용한다.

    python3 experiments/benchmarks/llm_provider_baseline.py --base-url http://127.0.0.1:8090 --repeat 10
"""

from __future__ import annotations

import argparse
import ast
import json
import operator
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
    "tool-sum": [{"role": "user", "content": "Use the calculator to compute (100 + 250) / 5."}],
    "tool-implicit": [{"role": "user", "content": "How much is 17 times 23?"}],
}
# 툴 호출 요청별 기대 계산값. "tool-implicit"은 툴 사용을 지시하지 않는 경우의 선택 비율 확인용
TOOL_EXPECTED = {"tool": 1234 * 5678, "tool-sum": 70, "tool-implicit": 17 * 23}
_BINARY_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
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


def evaluate_expression(expression: str) -> float | None:
    """사칙연산·괄호·부호만 허용한 식 계산 (ast 기반). 그 밖의 구문이면 None."""

    def walk(node: ast.AST) -> float:
        if isinstance(node, ast.Expression):
            return walk(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, int | float):
            return float(node.value)
        if isinstance(node, ast.BinOp) and type(node.op) in _BINARY_OPS:
            return _BINARY_OPS[type(node.op)](walk(node.left), walk(node.right))
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub | ast.UAdd):
            value = walk(node.operand)
            return -value if isinstance(node.op, ast.USub) else value
        raise ValueError(f"unsupported syntax: {type(node).__name__}")

    try:
        return walk(ast.parse(expression, mode="eval"))
    except (SyntaxError, ValueError, ZeroDivisionError):
        return None


def tool_call_succeeded(payload: dict[str, Any], expected: float) -> bool:
    calls = payload["choices"][0]["message"].get("tool_calls") or []
    for call in calls:
        if call["function"]["name"] != "calculator":
            continue
        try:
            arguments = json.loads(call["function"]["arguments"] or "{}")
        except json.JSONDecodeError:
            return False
        value = evaluate_expression(str(arguments.get("expression", "")))
        return value is not None and abs(value - expected) < 1e-9
    return False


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
            expected = TOOL_EXPECTED.get(prompt_name)
            if expected is not None:
                body["tools"] = [CALCULATOR_TOOL]
            post(args.base_url, body, args.timeout)  # 워밍업: 모델 적재 시간 제외
            latencies, signatures, tool_successes = [], [], 0
            for attempt in range(args.repeat):
                latency_ms, payload = post(args.base_url, body, args.timeout)
                signature = output_signature(payload)
                latencies.append(latency_ms)
                signatures.append(signature)
                succeeded = expected is not None and tool_call_succeeded(payload, expected)
                tool_successes += int(succeeded)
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
                            "tool_call_succeeded": succeeded if expected is not None else None,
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
                    "tool_call_success_rate": (
                        round(tool_successes / args.repeat, 3) if expected is not None else None
                    ),
                }
            )
    raw.close()
    (run_dir / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(f"run_id={run_id}")
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
