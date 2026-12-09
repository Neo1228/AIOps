#!/usr/bin/env python3
"""EXP-0092: chat-api 대화 API로 다중 항목 요청을 N회 보내 Run 상태·스텝·토큰·응답 유무를 기록한다.

사용: python3 docs/evidence/2026-12-09/step-limit/probe.py --agent-id <uuid> --label <name> --runs 5 --out <dir>
"""

import argparse
import json
import subprocess
import time
import urllib.error
import urllib.request
import uuid

CHAT = "http://127.0.0.1:8080"
WORKSPACE = "00000000-0000-4000-8000-000000000001"
PROMPT = (
    "현재 PostgreSQL 연결 수와 HTTP p95 지표를 infra_metrics preset으로 조회하고, "
    "증거 사진과 Grafana trace 링크까지 포함해 설명해줘."
)


def post(path, body, headers=None):
    request = urllib.request.Request(
        CHAT + path,
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json", **(headers or {})},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=330) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read() or b"{}")


def psql(sql):
    out = subprocess.run(
        [
            "docker",
            "exec",
            "aiops-postgres-1",
            "psql",
            "-U",
            "orchestrator",
            "-d",
            "orchestrator",
            "-At",
            "-F",
            "|",
            "-c",
            sql,
        ],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    return [line.split("|") for line in out.splitlines() if line]


def run_facts(run_id):
    run = psql(
        "SELECT status, coalesce(incomplete_reason,''), coalesce(error_code,''), (output IS NOT NULL AND output <> '') "
        f"FROM agent_run WHERE run_id = '{run_id}'"
    )[0]
    steps = psql(
        "SELECT sequence, kind, coalesce(tool_name,''), status, input_tokens, output_tokens "
        f"FROM agent_step WHERE run_id = '{run_id}' ORDER BY sequence"
    )
    return {
        "run_status": run[0],
        "incomplete_reason": run[1] or None,
        "run_error_code": run[2] or None,
        "run_output_present": run[3] == "t",
        "step_count": len(steps),
        "steps": [
            {
                "sequence": int(s[0]),
                "kind": s[1],
                "tool": s[2] or None,
                "status": s[3],
                "input_tokens": int(s[4]),
                "output_tokens": int(s[5]),
            }
            for s in steps
        ],
        "input_tokens": sum(int(s[4]) for s in steps),
        "output_tokens": sum(int(s[5]) for s in steps),
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--agent-id", required=True)
    parser.add_argument("--label", required=True)
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("--out", required=True)
    parser.add_argument("--prompt", default=PROMPT)
    args = parser.parse_args()
    results = []
    for index in range(1, args.runs + 1):
        _, conversation = post(
            "/v1/conversations",
            {"workspace_id": WORKSPACE, "agent_id": args.agent_id, "title": f"exp-0092-{args.label}-{index}"},
            {"Idempotency-Key": str(uuid.uuid4())},
        )
        started = time.monotonic()
        status, body = post(
            f"/v1/conversations/{conversation['conversation_id']}/messages",
            {"content": args.prompt},
            {"Idempotency-Key": str(uuid.uuid4())},
        )
        latency = round(time.monotonic() - started, 3)
        assistant = body.get("assistant_message", {})
        record = {
            "label": args.label,
            "index": index,
            "http_status": status,
            "latency_s": latency,
            "message_status": assistant.get("status"),
            "run_id": assistant.get("run_id"),
            "answer_present": bool(assistant.get("content")),
            "answer_chars": len(assistant.get("content") or ""),
            "step_limit_notice": "단계 한도로 일부 항목" in (assistant.get("content") or ""),
            "message_error": assistant.get("error"),
            "answer": assistant.get("content"),
        }
        if assistant.get("run_id"):
            record.update(run_facts(assistant["run_id"]))
        elif body.get("run_id"):
            record.update(run_facts(body["run_id"]))
        results.append(record)
        print(
            json.dumps({k: v for k, v in record.items() if k not in ("answer", "steps")}, ensure_ascii=False)
        )
    with open(f"{args.out}/{args.label}.json", "w") as handle:
        json.dump(
            {"agent_id": args.agent_id, "prompt": args.prompt, "results": results},
            handle,
            ensure_ascii=False,
            indent=2,
        )


if __name__ == "__main__":
    main()
