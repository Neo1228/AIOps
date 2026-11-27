"""부하 단독 실행 (`make exp-load`). 주입 없음, 구간 1개(w1).

무효 입력 혼합은 정답 기록이 필요하므로 실행기의 `request.invalid-payload` 메커니즘으로만 사용.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

import httpx

from aiops_experiments.loadgen.adapters.chat_api import (
    CONNECTION_LIMITS,
    DEFAULT_AGENT_ID,
    DEFAULT_TIMEOUT_SECONDS,
    DEFAULT_WORKSPACE_ID,
    ChatApiMessageSender,
)
from aiops_experiments.loadgen.adapters.jsonl import LOAD_FILE_NAME, JsonlRecordSink
from aiops_experiments.loadgen.application.generator import LoadGenerator, SystemClock
from aiops_experiments.loadgen.domain.schedule import LoadSchedule
from aiops_experiments.loadgen.domain.workload import MessageMix
from aiops_experiments.run_id import allocate_run_dir
from aiops_experiments.run_manifest import write_manifest


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="aiops_experiments.loadgen", description="고정 RPS 부하 생성")
    parser.add_argument("--rps", type=float, default=1.0)
    parser.add_argument("--duration", type=float, default=60.0, help="초")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--chat-api-url", default="http://127.0.0.1:8080")
    parser.add_argument("--workspace-id", default=DEFAULT_WORKSPACE_ID)
    parser.add_argument("--agent-id", default=DEFAULT_AGENT_ID)
    parser.add_argument("--runs-dir", type=Path, default=Path("experiments/runs"))
    return parser.parse_args(argv)


async def run(args: argparse.Namespace) -> str:
    schedule = LoadSchedule.from_durations(args.rps, [args.duration])
    run_id, run_dir = allocate_run_dir(args.runs_dir)
    clock = SystemClock()
    async with httpx.AsyncClient(
        base_url=args.chat_api_url, timeout=DEFAULT_TIMEOUT_SECONDS, limits=CONNECTION_LIMITS
    ) as client:
        sender = await ChatApiMessageSender.prepare(client, args.workspace_id, args.agent_id)
        with JsonlRecordSink(run_dir / LOAD_FILE_NAME) as sink:
            generator = LoadGenerator(schedule, MessageMix(args.seed), sender, sink, clock)
            started_at = clock.utc_now()
            try:
                await generator.run()
            finally:
                write_manifest(
                    run_dir,
                    run_id,
                    schedule,
                    args.seed,
                    args.chat_api_url,
                    started_at,
                    clock.utc_now(),
                    generator.record_count,
                )
    print(f"run_id={run_id} records={generator.record_count} dir={run_dir}")
    return run_id


def main(argv: list[str] | None = None) -> int:
    try:
        asyncio.run(run(parse_args(argv)))
    except KeyboardInterrupt:
        print("interrupted", file=sys.stderr)
        return 130
    return 0
