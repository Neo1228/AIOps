#!/usr/bin/env python3
"""EXP-0094: chat-api 대화 API로 Incident·KPI 질문을 보내 응답과 툴 호출 단계를 기록한다 (probe.py 방식, EXP-0092 재사용).

사용: python3 docs/evidence/2026-12-09/incident-bridge/chat-probe.py --label <name> --prompt '<질문>' --out <dir>
"""

import argparse
import importlib.util
import json
import pathlib
import time
import uuid

spec = importlib.util.spec_from_file_location(
    "step_limit_probe", pathlib.Path(__file__).parent.parent / "step-limit" / "probe.py"
)
base = importlib.util.module_from_spec(spec)
spec.loader.exec_module(base)

AGENT_BASIC = "00000000-0000-4000-8000-000000000101"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--label", required=True)
    parser.add_argument("--prompt", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--agent-id", default=AGENT_BASIC)
    args = parser.parse_args()
    _, conversation = base.post(
        "/v1/conversations",
        {"workspace_id": base.WORKSPACE, "agent_id": args.agent_id, "title": f"exp-0094-{args.label}"},
        {"Idempotency-Key": str(uuid.uuid4())},
    )
    started = time.monotonic()
    status, body = base.post(
        f"/v1/conversations/{conversation['conversation_id']}/messages",
        {"content": args.prompt},
        {"Idempotency-Key": str(uuid.uuid4())},
    )
    assistant = body.get("assistant_message", {})
    record = {
        "label": args.label,
        "prompt": args.prompt,
        "http_status": status,
        "latency_s": round(time.monotonic() - started, 3),
        "message_status": assistant.get("status"),
        "run_id": assistant.get("run_id"),
        "answer": assistant.get("content"),
    }
    if assistant.get("run_id"):
        record.update(base.run_facts(assistant["run_id"]))
    with open(f"{args.out}/{args.label}.json", "w") as handle:
        json.dump(record, handle, ensure_ascii=False, indent=2)
    print(json.dumps({k: v for k, v in record.items() if k not in ("answer", "steps")}, ensure_ascii=False))
    print(record["answer"])


if __name__ == "__main__":
    main()
