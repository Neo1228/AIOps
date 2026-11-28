from __future__ import annotations

import asyncio
import gzip
import json
from pathlib import Path

import httpx

from aiops_experiments.artifact_files import find_metric_snapshot, metric_samples, read_text
from aiops_experiments.runner.adapters.observation import PrometheusSnapshotCollector

PROM_TEXT = (
    "# HELP hikaricp_connections_max Max connections\n"
    "# TYPE hikaricp_connections_max gauge\n"
    'hikaricp_connections_max{application="usage-service",pool="usage-db"} 10.0\n'
    'hikaricp_connections_max_total{pool="x"} 3.0\n'
    "process_uptime_seconds 12.5\n"
)


def test_read_text_accepts_plain_and_gzip(tmp_path: Path) -> None:
    (tmp_path / "a.prom").write_text(PROM_TEXT, encoding="utf-8")
    (tmp_path / "a.prom.gz").write_bytes(gzip.compress(PROM_TEXT.encode()))

    assert read_text(tmp_path / "a.prom") == read_text(tmp_path / "a.prom.gz") == PROM_TEXT


def test_find_metric_snapshot_prefers_gzip_and_falls_back_to_plain(tmp_path: Path) -> None:
    metrics = tmp_path / "metrics"
    metrics.mkdir()
    (metrics / "b0-usage-service.prom").write_text(PROM_TEXT)
    (metrics / "b1-usage-service.prom").write_text(PROM_TEXT)
    (metrics / "b1-usage-service.prom.gz").write_bytes(gzip.compress(PROM_TEXT.encode()))

    assert find_metric_snapshot(tmp_path, 0, "usage-service") == metrics / "b0-usage-service.prom"
    assert find_metric_snapshot(tmp_path, 1, "usage-service") == metrics / "b1-usage-service.prom.gz"
    assert find_metric_snapshot(tmp_path, 2, "usage-service") is None


def test_metric_samples_matches_exact_name_with_labels() -> None:
    assert metric_samples(PROM_TEXT, "hikaricp_connections_max") == [
        ({"application": "usage-service", "pool": "usage-db"}, 10.0)
    ]
    assert metric_samples(PROM_TEXT, "process_uptime_seconds") == [({}, 12.5)]
    assert metric_samples(PROM_TEXT, "missing") == []


def test_snapshot_collector_writes_gzip_snapshot_and_index(tmp_path: Path) -> None:
    transport = httpx.MockTransport(lambda request: httpx.Response(200, text=PROM_TEXT))

    async def run() -> None:
        async with httpx.AsyncClient(transport=transport) as client:
            collector = PrometheusSnapshotCollector(
                client, tmp_path, {"usage-service": "http://usage/metrics"}
            )
            await collector.snapshot(3)

    asyncio.run(run())

    (entry,) = [json.loads(line) for line in (tmp_path / "metrics/snapshots.jsonl").read_text().splitlines()]
    assert entry["file"] == "b3-usage-service.prom.gz"
    path = find_metric_snapshot(tmp_path, 3, "usage-service")
    assert path is not None and read_text(path) == PROM_TEXT
