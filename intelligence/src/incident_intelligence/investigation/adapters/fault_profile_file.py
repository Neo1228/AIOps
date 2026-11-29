"""분석 측 장애 주입 설정 파일(TOML) 읽기. 형식: `investigation/domain/fault_profile.py`, 예시: `intelligence/fault-profiles/`."""

import tomllib
from pathlib import Path

from incident_intelligence.investigation.domain.fault_profile import FaultProfile


def read_fault_profile(path: Path) -> FaultProfile:
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as error:
        raise ValueError(f"{path}: TOML 형식 오류 ({error})") from error
    try:
        return FaultProfile.from_mapping(data)
    except (ValueError, TypeError, AttributeError) as error:
        raise ValueError(f"{path}: {error}") from error
