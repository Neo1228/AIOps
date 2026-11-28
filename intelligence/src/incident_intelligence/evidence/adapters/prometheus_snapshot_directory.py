"""`experiments/runs/<run_id>/metrics/` 읽기 (읽기 전용).

- `snapshots.jsonl`: 1줄 = 스냅샷 1개 `{"boundary", "service", "ts", "file"}`
- `<file>`: Prometheus 텍스트 노출 형식(`.prom`) 또는 gzip(`.prom.gz`)
  (<https://prometheus.io/docs/instrumenting/exposition_formats/#text-based-format>)
"""

import gzip
import json
import math
import re
from collections.abc import Iterable
from pathlib import Path

from incident_intelligence.evidence.domain.metric import Labels, MetricSnapshot, SeriesKey
from incident_intelligence.ingestion.domain.log_line import parse_timestamp

METRICS_DIRECTORY = "metrics"
MANIFEST_FILE = "snapshots.jsonl"
SAMPLE = re.compile(r"^(?P<name>[A-Za-z_:][\w:]*)(?:\{(?P<labels>.*)\})?\s+(?P<value>\S+)(?:\s+\S+)?$")
LABEL = re.compile(r'(?P<key>[A-Za-z_]\w*)="(?P<value>(?:[^"\\]|\\.)*)"')


class PrometheusSnapshotDirectory:
    def __init__(self, runs_dir: Path) -> None:
        self._runs_dir = runs_dir

    def read_snapshots(self, run_id: str) -> list[MetricSnapshot]:
        directory = self._runs_dir / run_id / METRICS_DIRECTORY
        manifest = directory / MANIFEST_FILE
        if not manifest.is_file():
            return []
        snapshots: list[MetricSnapshot] = []
        for line in manifest.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            entry = json.loads(line)
            if "file" not in entry:  # 수집 실패 경계(예: {"error": "ReadTimeout"}) → 근거 없음
                continue
            path = _existing(directory, str(entry["file"]))
            if path is None:
                continue
            snapshots.append(
                MetricSnapshot(
                    service=str(entry["service"]),
                    boundary=int(entry["boundary"]),
                    taken_at=parse_timestamp(str(entry["ts"])),
                    location=f"{METRICS_DIRECTORY}/{path.name}",
                    samples=parse_exposition(_text_lines(path)),
                )
            )
        return snapshots


def _existing(directory: Path, name: str) -> Path | None:
    stem = name.removesuffix(".gz")
    for candidate in (directory / name, directory / stem, directory / f"{stem}.gz"):
        if candidate.is_file():
            return candidate
    return None


def _text_lines(path: Path) -> Iterable[str]:
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8", errors="replace") as handle:
        yield from handle


def parse_exposition(lines: Iterable[str]) -> dict[SeriesKey, float]:
    samples: dict[SeriesKey, float] = {}
    for line in lines:
        text = line.strip()
        if not text or text.startswith("#"):
            continue
        match = SAMPLE.match(text)
        if match is None:
            continue
        try:
            value = float(match["value"])
        except ValueError:
            continue
        if math.isnan(value):
            continue
        labels: Labels = tuple(
            sorted((label["key"], label["value"]) for label in LABEL.finditer(match["labels"] or ""))
        )
        samples[(match["name"], labels)] = value
    return samples
