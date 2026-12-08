"""에이전트 실패 경로 측정: 단계 초과(INCOMPLETE)와 도구 입력 오류 복구.

사용:
    python3 experiments/tools/agent_failure_probe.py --runs 2 --out experiments/runs/agent-failure.json
"""

from __future__ import annotations

import argparse
import json
import time
import urllib.request
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ORCHESTRATOR = "http://127.0.0.1:8081"
WORKSPACE = "00000000-0000-4000-8000-000000000001"
STEP_LIMITED = "00000000-0000-4000-8000-000000000103"
BASIC = "00000000-0000-4000-8000-000000000101"

CASES = [
    {
        "id": "max-steps",
        "agent_id": STEP_LIMITED,
        "prompt": "17*23을 계산기 도구로 계산해 숫자만 답해.",
        "expected_status": "INCOMPLETE",
        "expected_reason": "MAX_STEPS_EXCEEDED",
    },
    {
        "id": "six-step-induction",
        "agent_id": BASIC,
        "prompt": "계산기 도구를 사용해 다음을 하나씩 계산하고 각 결과를 'n: 값' 형식으로 출력해: "
        "11+11, 22+22, 33+33, 44+44, 55+55, 66+66, 77+77, 88+88.",
        "expected_status": "INCOMPLETE",
        "expected_reason": "MAX_STEPS_EXCEEDED",
    },
    {
        "id": "invalid-tool-input",
        "agent_id": BASIC,
        "prompt": "계산기 도구로 1을 0으로 나누는 계산을 시도하고, 오류가 나면 한 문장으로 설명해.",
        "expected_status": "COMPLETED",
        "expected_reason": None,
    },
]


def post(path: str, body: dict[str, Any]) -> dict[str, Any]:
    request = urllib.request.Request(
        ORCHESTRATOR + path,
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json", "Idempotency-Key": str(uuid.uuid4())},
    )
    with urllib.request.urlopen(request, timeout=180) as response:  # noqa: S310 (로컬)
        return json.loads(response.read().decode("utf-8"))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=int, default=2)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    results: list[dict[str, Any]] = []
    for run in range(args.runs):
        for case in CASES:
            started = time.monotonic()
            response = post(
                "/v1/agent-runs",
                {
                    "workspace_id": WORKSPACE,
                    "agent_id": case["agent_id"],
                    "conversation_id": str(uuid.uuid4()),
                    "message_id": str(uuid.uuid4()),
                    "input_messages": [{"role": "USER", "content": case["prompt"]}],
                },
            )
            latency = round((time.monotonic() - started) * 1000, 1)
            status = response.get("status")
            reason = response.get("incomplete_reason")
            results.append(
                {
                    "run": run + 1,
                    "case": case["id"],
                    "status": status,
                    "incomplete_reason": reason,
                    "expected_status": case["expected_status"],
                    "status_ok": status == case["expected_status"] and reason == case.get("expected_reason"),
                    "latency_ms": latency,
                    "content": ((response.get("output") or {}).get("content") or "")[:300],
                }
            )
    summary = {
        "requests": len(results),
        "status_pass": sum(1 for item in results if item["status_ok"]),
        "by_case": {
            case["id"]: {
                "status_pass": sum(1 for item in results if item["case"] == case["id"] and item["status_ok"])
            }
            for case in CASES
        },
    }
    document = {"started_at": datetime.now(UTC).isoformat(), "summary": summary, "results": results}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(document, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
