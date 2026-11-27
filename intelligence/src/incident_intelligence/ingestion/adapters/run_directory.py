"""`experiments/runs/<run_id>/` 읽기 (읽기 전용). 사용 파일: `run.json`(시각), `logs/*.log`, `load.jsonl`."""

import json
from collections.abc import Iterator
from pathlib import Path

from incident_intelligence.ingestion.application.ingest_run import RunObservations, SourceLine
from incident_intelligence.ingestion.domain.log_line import parse_timestamp

LOGS_DIRECTORY = "logs"
LOAD_FILE = "load.jsonl"
MANIFEST_FILE = "run.json"


class RunDirectoryReader:
    def __init__(self, runs_dir: Path) -> None:
        self._runs_dir = runs_dir

    def read(self, run_id: str) -> RunObservations:
        directory = self._runs_dir / run_id
        if not directory.is_dir():
            raise FileNotFoundError(f"관측 디렉터리 부재: {directory}")
        started_at = ended_at = None
        manifest = directory / MANIFEST_FILE
        if manifest.is_file():
            content = json.loads(manifest.read_text(encoding="utf-8"))
            if content.get("started_at"):
                started_at = parse_timestamp(content["started_at"])
            if content.get("ended_at"):
                ended_at = parse_timestamp(content["ended_at"])
        return RunObservations(
            run_id=run_id,
            started_at=started_at,
            ended_at=ended_at,
            service_log_lines=self._service_log_lines(directory),
            load_lines=_lines(directory / LOAD_FILE, LOAD_FILE),
        )

    @staticmethod
    def _service_log_lines(directory: Path) -> Iterator[tuple[str, SourceLine]]:
        for path in sorted((directory / LOGS_DIRECTORY).glob("*.log")):
            for line in _lines(path, f"{LOGS_DIRECTORY}/{path.name}"):
                yield path.stem, line


def _lines(path: Path, location: str) -> Iterator[SourceLine]:
    if not path.is_file():
        return
    with path.open(encoding="utf-8", errors="replace") as handle:
        for number, text in enumerate(handle, start=1):
            yield SourceLine(location, number, text)
