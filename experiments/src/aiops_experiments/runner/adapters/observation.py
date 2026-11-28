"""관측 데이터 수집 (experiments/runs/<run_id>/).

| 수집기 | 산출물 |
| `PrometheusSnapshotCollector` | `metrics/b<경계>-<서비스>.prom.gz`(gzip), `metrics/snapshots.jsonl` |
| `ComposeLogCollector` | `logs/<서비스>.log` (실행 구간 컨테이너 로그, 읽기 전용 docker 사용) |
| `RunTraceCollector` | `traces.jsonl.gz` (Collector 출력에서 실행 구간 span 추출, ADR-0014) |
| `ManifestCollector` | `run.json` |

주입 제어 요청(`/admin/` 경로) 접근 로그 줄은 관측 로그에서 제외, 제외 건수는 정답 쪽 기록 (AGENTS.md R4).
"""

from __future__ import annotations

import asyncio
import gzip
import json
import re
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx

from aiops_experiments.artifact_files import METRICS_DIRECTORY, snapshot_file_name
from aiops_experiments.loadgen.application.generator import LoadGenerator
from aiops_experiments.run_manifest import write_manifest
from aiops_experiments.run_traces import (
    FLUSH_TIMEOUT_SECONDS,
    TRACE_FILE_NAME,
    TraceWindow,
    collector_trace_files,
    extract_run_traces,
    wait_for_flush,
)

# target-system.md §1 포트. llm-provider는 Prometheus 엔드포인트 없음
PROMETHEUS_TARGETS = {
    "chat-api": "http://127.0.0.1:8080/actuator/prometheus",
    "agent-orchestrator": "http://127.0.0.1:8081/actuator/prometheus",
    "llm-gateway": "http://127.0.0.1:8082/actuator/prometheus",
    "usage-service": "http://127.0.0.1:8083/actuator/prometheus",
    "tool-runtime": "http://127.0.0.1:8084/actuator/prometheus",
}
COMPOSE_SERVICES = (*PROMETHEUS_TARGETS, "llm-provider")
INJECTION_CONTROL_LINE = re.compile(r"/admin/")
LOG_UNTIL_MARGIN = timedelta(seconds=2)


def _iso(moment: datetime) -> str:
    return moment.isoformat(timespec="milliseconds")


class PrometheusSnapshotCollector:
    def __init__(self, client: httpx.AsyncClient, run_dir: Path, targets: Mapping[str, str] | None = None):
        self._client = client
        self._targets = dict(targets or PROMETHEUS_TARGETS)
        self._dir = run_dir / METRICS_DIRECTORY
        self._dir.mkdir(exist_ok=True)
        self._failures = 0

    async def snapshot(self, boundary: int) -> None:
        results = await asyncio.gather(*(self._scrape(boundary, s, url) for s, url in self._targets.items()))
        with (self._dir / "snapshots.jsonl").open("a", encoding="utf-8") as index:
            for entry in results:
                index.write(json.dumps(entry, ensure_ascii=False) + "\n")

    async def _scrape(self, boundary: int, service: str, url: str) -> dict[str, Any]:
        scraped_at = datetime.now(UTC)
        entry: dict[str, Any] = {"boundary": boundary, "service": service, "ts": _iso(scraped_at)}
        try:
            response = await self._client.get(url)
            response.raise_for_status()
        except httpx.HTTPError as exc:
            self._failures += 1
            return {**entry, "error": type(exc).__name__}
        file_name = snapshot_file_name(boundary, service)
        (self._dir / file_name).write_bytes(gzip.compress(response.content, compresslevel=6))
        return {**entry, "file": file_name}

    async def finalize(self, started_at: datetime, ended_at: datetime) -> Mapping[str, Any]:
        return {"scrape_failures": self._failures}


class RunTraceCollector:
    """실행 종료 후 Collector 기록 대기(최대 10 s) → 실행 구간 span을 `traces.jsonl.gz`로 추출."""

    def __init__(
        self,
        traces_dir: Path,
        run_dir: Path,
        flush_timeout_seconds: float = FLUSH_TIMEOUT_SECONDS,
        flush_poll_seconds: float = 0.5,
    ) -> None:
        self._traces_dir = traces_dir
        self._destination = run_dir / TRACE_FILE_NAME
        self._flush_timeout_seconds = flush_timeout_seconds
        self._flush_poll_seconds = flush_poll_seconds

    async def snapshot(self, boundary: int) -> None:
        return None

    async def finalize(self, started_at: datetime, ended_at: datetime) -> Mapping[str, Any]:
        if not collector_trace_files(self._traces_dir):
            return {"error": f"no collector trace file in {self._traces_dir}"}
        flushed, waited = await wait_for_flush(
            self._traces_dir, ended_at, self._flush_timeout_seconds, self._flush_poll_seconds
        )
        sources = collector_trace_files(self._traces_dir)  # 대기 중 회전 반영
        window = TraceWindow.for_run(started_at, ended_at)
        extraction = await asyncio.to_thread(extract_run_traces, sources, window, self._destination)
        return {
            "file": TRACE_FILE_NAME,
            "spans": extraction.spans,
            "bytes": extraction.bytes_written,
            "files_scanned": extraction.files_scanned,
            "flush_observed": flushed,
            "flush_wait_seconds": waited,
        }


class ComposeLogCollector:
    def __init__(self, compose_file: Path, run_dir: Path, services: Sequence[str] = COMPOSE_SERVICES):
        self._compose_file = compose_file
        self._services = tuple(services)
        self._dir = run_dir / "logs"

    async def snapshot(self, boundary: int) -> None:
        return None

    async def finalize(self, started_at: datetime, ended_at: datetime) -> Mapping[str, Any]:
        self._dir.mkdir(exist_ok=True)
        excluded: dict[str, int] = {}
        failures: dict[str, str] = {}
        for service in self._services:
            process = await asyncio.create_subprocess_exec(
                *("docker", "compose", "-f", str(self._compose_file), "logs", "--no-color", "--timestamps"),
                *("--since", _iso(started_at), "--until", _iso(ended_at + LOG_UNTIL_MARGIN), service),
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, stderr = await process.communicate()
            if process.returncode != 0:
                failures[service] = stderr.decode(errors="replace").strip()[:300]
                continue
            kept, dropped = [], 0
            for line in stdout.decode(errors="replace").splitlines(keepends=True):
                if INJECTION_CONTROL_LINE.search(line):
                    dropped += 1
                else:
                    kept.append(line)
            (self._dir / f"{service}.log").write_text("".join(kept), encoding="utf-8")
            excluded[service] = dropped
        return {"excluded_injection_control_lines": excluded, "failures": failures}


class ManifestCollector:
    def __init__(self, run_dir: Path, run_id: str, generator: LoadGenerator, seed: int, target_url: str):
        self._run_dir = run_dir
        self._run_id = run_id
        self._generator = generator
        self._seed = seed
        self._target_url = target_url

    async def snapshot(self, boundary: int) -> None:
        return None

    async def finalize(self, started_at: datetime, ended_at: datetime) -> Mapping[str, Any]:
        write_manifest(
            self._run_dir,
            self._run_id,
            self._generator.schedule,
            self._seed,
            self._target_url,
            started_at,
            ended_at,
            self._generator.record_count,
        )
        return {}
