"""실행 종료 후 SSM 복원 독립 확인 (AGENTS.md R6, 실행기 자체 확인과 별개). `run_batch.sh`가 실행마다 호출.

- 기준: `experiments/runs/<run_id>/changes.jsonl` 항목별 첫 기록의 `previous_value`(실행 전 값)
- 확인: SSM `GetParameter` 현재 값 = 실행 전 값. 변경 기록 부재·0건 = 확인 대상 없음(통과)

사용:
    uv run --project experiments --locked python experiments/tools/ssm_restore_check.py \\
      --runs-dir experiments/runs [--ssm-endpoint-url http://127.0.0.1:4566] <run_id>

출력(TSV): 항목, 실행 전 값, 현재 값, 결과(restored|changed). 종료 코드: 0 전부 복원, 3 미복원 항목 있음, 2 입력·조회 오류
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

import httpx

from aiops_experiments.runner.adapters.change_log import CHANGE_LOG_FILE, original_values
from aiops_experiments.runner.adapters.preconditions import DEFAULT_SSM_ENDPOINT, SsmParameterStore
from aiops_experiments.runner.application.experiment import PreconditionError


async def current_values(endpoint: str, names: list[str]) -> dict[str, str | None]:
    async with httpx.AsyncClient(base_url=endpoint, timeout=httpx.Timeout(5.0)) as client:
        store = SsmParameterStore(client)
        return {name: await store.find_parameter(name) for name in names}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="실행 종료 후 SSM 복원 독립 확인")
    parser.add_argument("--runs-dir", type=Path, default=Path("experiments/runs"))
    parser.add_argument("--ssm-endpoint-url", default=DEFAULT_SSM_ENDPOINT)
    parser.add_argument("run_id")
    args = parser.parse_args(argv)
    path = args.runs_dir / args.run_id / CHANGE_LOG_FILE
    if not path.is_file():
        return 0
    try:
        records = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
        originals = original_values(records)
        current = asyncio.run(current_values(args.ssm_endpoint_url, sorted(originals)))
    except (OSError, ValueError, KeyError, PreconditionError) as exc:
        print(f"ssm restore check failed: {exc!r}", file=sys.stderr)
        return 2
    changed = 0
    for name in sorted(originals):
        restored = current[name] == originals[name]
        changed += not restored
        print(f"{name}\t{originals[name]}\t{current[name]}\t{'restored' if restored else 'changed'}")
    return 3 if changed else 0


if __name__ == "__main__":
    sys.exit(main())
