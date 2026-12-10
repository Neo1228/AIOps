"""저장소 실제 파일에서 읽은 사실 (온톨로지와 대조할 값). 값 객체, 파일 읽기는 `adapters/repository_files.py`."""

from collections.abc import Mapping
from dataclasses import dataclass


@dataclass(frozen=True)
class RepositoryFacts:
    compose_ports: Mapping[str, int]  # compose 서비스 → 호스트 포트
    compose_calls: frozenset[
        tuple[str, str]
    ]  # (호출 서비스, 대상 서비스): `<X>_BASE_URL: http://<대상>:<포트>`
    compose_databases: Mapping[str, str]  # 서비스 → `SPRING_DATASOURCE_URL`의 데이터베이스 이름
    documented_ports: Mapping[str, int]  # docs/architecture/target-system.md 포트 표
    queues: frozenset[str]  # 초기화 스크립트의 큐
    parameters: frozenset[str]  # 초기화 스크립트의 SSM 파라미터
    detection_families: Mapping[str, str]  # 감지 신호 → 계열 (monitoring.domain.detection)
    evidence_signals: frozenset[str]  # 증거 신호 종류 (evidence.domain.metric)
