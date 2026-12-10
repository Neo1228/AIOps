"""저장소 파일에서 `RepositoryFacts` 읽기: compose, 초기화 스크립트, 문서 포트 표, 감지·증거 신호 코드.

compose·셸 배열은 형식이 고정이라 정규식으로 읽음 (YAML 파서 의존 추가 없음). 파일 부재는 `FileNotFoundError`,
형식 변경으로 읽지 못한 항목은 빈 결과 → 정합 검사 위반으로 드러남.
"""

import re
from pathlib import Path

from incident_intelligence.evidence.domain.metric import SignalKind
from incident_intelligence.monitoring.domain.detection import FAMILIES
from incident_intelligence.ontology.domain.repository_facts import RepositoryFacts

REPOSITORY_ROOT = Path(__file__).resolve().parents[5]
COMPOSE = Path("infra/compose.yaml")
INIT_SCRIPT = Path("infra/aws/init/ready.d/01-aiops-target-resources.sh")
TARGET_DOC = Path("docs/architecture/target-system.md")

SERVICE_HEADER = re.compile(r"^  ([a-z0-9-]+):\s*$")
PORT_MAPPING = re.compile(r'^\s+- "127\.0\.0\.1:(\d+):\d+"')
CALL_URL = re.compile(r"^\s+[A-Z0-9_]+_BASE_URL:\s*http://([a-z0-9-]+):\d+")
DATASOURCE = re.compile(r"^\s+SPRING_DATASOURCE_URL:\s*jdbc:postgresql://[a-z0-9-]+:\d+/([a-z0-9_]+)")
DOC_PORT = re.compile(r"^\|\s*([a-z0-9-]+)\s*\|\s*(\d+)\s*\|\s*$")
ARRAY_ENTRY = re.compile(r'^\s+"([^"]+)"\s*$')


def _array(text: str, name: str) -> list[str]:
    """셸 배열 `NAME=( "항목" ... )`의 항목 (따옴표 안 문자열)."""
    entries: list[str] = []
    inside = False
    for line in text.splitlines():
        if line.startswith(f"{name}=("):
            inside = True
        elif inside and line.strip() == ")":
            break
        elif inside and (match := ARRAY_ENTRY.match(line)):
            entries.append(match.group(1))
    return entries


def read_repository_facts(root: Path = REPOSITORY_ROOT) -> RepositoryFacts:
    ports: dict[str, int] = {}
    calls: set[tuple[str, str]] = set()
    databases: dict[str, str] = {}
    current: str | None = None
    in_services = False
    for line in (root / COMPOSE).read_text(encoding="utf-8").splitlines():
        if line.startswith("services:"):
            in_services = True
            continue
        if in_services and line and not line.startswith(" "):
            break
        if (header := SERVICE_HEADER.match(line)) and in_services:
            current = header.group(1)
        elif current is None:
            continue
        elif match := PORT_MAPPING.match(line):
            ports.setdefault(current, int(match.group(1)))
        elif match := CALL_URL.match(line):
            calls.add((current, match.group(1)))
        elif match := DATASOURCE.match(line):
            databases[current] = match.group(1)
    documented: dict[str, int] = {}
    for line in (root / TARGET_DOC).read_text(encoding="utf-8").splitlines():
        if match := DOC_PORT.match(line):
            documented.setdefault(match.group(1), int(match.group(2)))
    script = (root / INIT_SCRIPT).read_text(encoding="utf-8")
    return RepositoryFacts(
        compose_ports=ports,
        compose_calls=frozenset(calls),
        compose_databases=databases,
        documented_ports=documented,
        queues=frozenset(entry.split()[0] for entry in _array(script, "QUEUES")),
        parameters=frozenset(entry.split()[0] for entry in _array(script, "PARAMETERS")),
        detection_families={signal.value: family.value for signal, family in FAMILIES.items()},
        evidence_signals=frozenset(kind.value for kind in SignalKind),
    )
