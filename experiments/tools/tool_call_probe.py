"""에이전트 다단계 도구 호출 품질 측정: chat-api 대화 + trace 도구 span 집계.

사용:
    python3 experiments/tools/tool_call_probe.py --out experiments/runs/tool-quality.json
"""

from __future__ import annotations

import argparse
import json
import re
import time
import urllib.request
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

CHAT_API = "http://127.0.0.1:8080"
WORKSPACE = "00000000-0000-4000-8000-000000000001"
AGENT = "00000000-0000-4000-8000-000000000101"
TRACES = Path("infra/otel/output/traces.jsonl")


def number_in(text: str, expected: str) -> bool:
    return expected in re.findall(r"\d+(?:\.\d+)?", text)


CASES: list[dict[str, Any]] = [
    {
        "id": "two-step-sum",
        "prompt": "17 곱하기 23을 계산기 도구로 계산한 뒤 결과에 5를 더해. 최종 숫자만 답해.",
        "check": lambda text: number_in(text, "396"),
        "expected_tools": ["calculator"],
        "expected_calls": {"calculator": 2},
    },
    {
        "id": "time-then-year",
        "prompt": "현재 시각을 current_time 도구로 조회한 뒤, 그 연도를 계산기 도구로 확인해 숫자만 답해.",
        "check": lambda text: number_in(text, str(datetime.now(UTC).year)),
        "expected_tools": ["current_time", "calculator"],
        "expected_calls": {"current_time": 1, "calculator": 1},
    },
    {
        "id": "three-step-arithmetic",
        "prompt": "(12+8)*3을 계산하고, 그 결과에서 7을 뺀 뒤, 마지막에 2로 나눠. 계산기 도구를 사용하고 최종 숫자만 답해.",
        "check": lambda text: number_in(text, "26.5"),
        "expected_tools": ["calculator"],
        "expected_calls": {"calculator": 3},
    },
    {
        "id": "no-tool",
        "prompt": "프랑스의 수도는? 한 단어로만 답해.",
        "check": lambda text: "파리" in text or text.strip().lower() == "paris",
        "expected_tools": [],
        "expected_calls": {},
        "forbidden_tools": ["calculator", "current_time"],
    },
    {
        "id": "year-mention-policy",
        "prompt": "2026년 AIP 정책을 한 문장으로 요약해.",
        "check": lambda text: bool(text.strip()),
        "expected_tools": [],
        "expected_calls": {},
        "forbidden_tools": ["calculator", "current_time"],
    },
    {
        "id": "divide-by-zero",
        "prompt": "5를 0으로 나누는 계산을 계산기 도구로 시도하고, 오류가 발생하면 한 문장으로 설명해.",
        "check": lambda text: (
            "0" in text
            and any(word in text.lower() for word in ("오류", "나눌", "불가", "error", "division"))
        ),
        "expected_tools": ["calculator"],
        "expected_calls": {"calculator": 1},
    },
]


def tools_ok(tools: list[str], expected: list[str], forbidden: list[str] | None = None) -> bool:
    """기대 도구가 모두 있고 금지 도구가 없으면 True. 호출 횟수는 판정하지 않는다."""
    return all(name in tools for name in expected) and not any(name in tools for name in (forbidden or []))


def post(path: str, body: dict[str, Any]) -> dict[str, Any]:
    request = urllib.request.Request(
        CHAT_API + path,
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json", "Idempotency-Key": str(uuid.uuid4())},
    )
    with urllib.request.urlopen(request, timeout=180) as response:  # noqa: S310 (로컬)
        return json.loads(response.read().decode("utf-8"))


def tool_spans(path: Path, offset: int) -> tuple[list[str], int]:
    if not path.exists():
        return [], offset
    with path.open("rb") as handle:
        handle.seek(offset)
        chunk = handle.read()
    tools: list[str] = []
    for line in chunk.splitlines():
        try:
            document = json.loads(line)
        except json.JSONDecodeError:
            continue
        for resource in document.get("resourceSpans", []):
            service = {
                attribute.get("key"): next(iter(attribute.get("value", {}).values()))
                for attribute in resource.get("resource", {}).get("attributes", [])
                if attribute.get("value")
            }.get("service.name")
            if service != "tool-runtime":
                continue
            for scope in resource.get("scopeSpans", []):
                for span in scope.get("spans", []):
                    attributes = {
                        attribute.get("key"): next(iter(attribute.get("value", {}).values()))
                        for attribute in span.get("attributes", [])
                        if attribute.get("value")
                    }
                    name = attributes.get("gen_ai.tool.name")
                    if name:
                        tools.append(str(name))
    return tools, offset + len(chunk)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--runs", type=int, default=2)
    parser.add_argument("--trace-settle-seconds", type=float, default=3.0)
    args = parser.parse_args()

    offset = TRACES.stat().st_size if TRACES.exists() else 0
    results: list[dict[str, Any]] = []
    for run in range(args.runs):
        for case in CASES:
            conversation = post("/v1/conversations", {"workspace_id": WORKSPACE, "agent_id": AGENT})
            conversation_id = conversation["conversation_id"]
            started = time.monotonic()
            response = post(f"/v1/conversations/{conversation_id}/messages", {"content": case["prompt"]})
            latency = round((time.monotonic() - started) * 1000, 1)
            assistant = response.get("assistant_message") or {}
            content = assistant.get("content") or ""
            time.sleep(args.trace_settle_seconds)  # Collector file flush 대기 후 구간 귀속
            tools, offset = tool_spans(TRACES, offset)
            results.append(
                {
                    "run": run + 1,
                    "case": case["id"],
                    "status": assistant.get("status"),
                    "check_ok": bool(case["check"](content)),
                    "tool_calls": tools,
                    "expected_tools": case["expected_tools"],
                    "expected_calls": case["expected_calls"],
                    "tools_ok": tools_ok(tools, case["expected_tools"], case.get("forbidden_tools")),
                    "latency_ms": latency,
                    "content": content[:300],
                    "conversation_id": conversation_id,
                }
            )

    summary = {
        "cases": len(CASES),
        "runs": args.runs,
        "requests": len(results),
        "check_pass": sum(1 for item in results if item["check_ok"]),
        "tools_expected_pass": sum(1 for item in results if item["tools_ok"]),
        "latency_p50_ms": sorted(item["latency_ms"] for item in results)[len(results) // 2],
        "by_case": {
            case["id"]: {
                "check_pass": sum(1 for item in results if item["case"] == case["id"] and item["check_ok"]),
                "tools_ok": sum(1 for item in results if item["case"] == case["id"] and item["tools_ok"]),
            }
            for case in CASES
        },
    }
    document = {
        "started_at": datetime.now(UTC).isoformat(),
        "summary": summary,
        "results": results,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(document, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
