"""시험 실행기의 SSM 파라미터 원복 목록."""

from __future__ import annotations

from collections.abc import Iterable


def reset_parameter_names(extra: Iterable[str] | None, default: str) -> set[str]:
    """기본 파라미터는 항상 포함하고, 추가 지정 파라미터를 합친다.

    추가 지정 시 기본 풀 파라미터가 빠지면 runbook이 바꾼 값이 다음 시험까지 남는다 (p28l 오염).
    """
    return {default, *(extra or ())}
