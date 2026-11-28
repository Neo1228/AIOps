"""실행 산출물 읽기: gzip 저장분(`.gz`)과 평문 모두 허용 (ADR-0014).

- 지표 스냅숏: `metrics/b<경계>-<서비스>.prom.gz`(ADR-0014 이후), `.prom`(이전 실행)
- Prometheus 텍스트 형식의 표본 추출: 실행기 사전 조건 반영 확인(실시간 응답)과 스냅숏 분석 공용
"""

from __future__ import annotations

import gzip
import re
from pathlib import Path
from typing import TextIO

METRICS_DIRECTORY = "metrics"
SNAPSHOT_SUFFIXES = (".prom.gz", ".prom")
_SAMPLE = re.compile(r"^(?P<name>[A-Za-z_:][A-Za-z0-9_:]*)(?:\{(?P<labels>[^}]*)\})?\s+(?P<value>\S+)")
_LABEL = re.compile(r'(?P<key>[A-Za-z_][A-Za-z0-9_]*)="(?P<value>(?:[^"\\]|\\.)*)"')


def open_text(path: Path) -> TextIO:
    """`.gz` 접미사면 gzip 해제, 아니면 평문. 텍스트 모드(UTF-8)."""
    if path.suffix == ".gz":
        return gzip.open(path, "rt", encoding="utf-8")
    return path.open("r", encoding="utf-8")


def read_text(path: Path) -> str:
    with open_text(path) as file:
        return file.read()


def snapshot_file_name(boundary: int, service: str) -> str:
    """새 스냅숏 파일 이름(gzip)."""
    return f"b{boundary}-{service}{SNAPSHOT_SUFFIXES[0]}"


def find_metric_snapshot(run_dir: Path, boundary: int, service: str) -> Path | None:
    """경계·서비스의 스냅숏 파일. `.prom.gz` 우선, 없으면 `.prom`, 둘 다 없으면 None."""
    for suffix in SNAPSHOT_SUFFIXES:
        path = run_dir / METRICS_DIRECTORY / f"b{boundary}-{service}{suffix}"
        if path.is_file():
            return path
    return None


def metric_samples(text: str, name: str) -> list[tuple[dict[str, str], float]]:
    """Prometheus 텍스트 형식에서 이름이 정확히 같은 표본 (라벨, 값). 주석 줄 제외."""
    samples = []
    for line in text.splitlines():
        if not line or line.startswith("#"):
            continue
        match = _SAMPLE.match(line)
        if match is None or match["name"] != name:
            continue
        labels = {m["key"]: m["value"] for m in _LABEL.finditer(match["labels"] or "")}
        samples.append((labels, float(match["value"])))
    return samples
