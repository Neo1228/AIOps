"""환경 변수 기반 설정."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass, field

DEFAULT_MODEL_MAP = "aiops-chat-small=qwen2.5:1.5b,aiops-chat-large=qwen2.5:3b"
DEFAULT_UPSTREAM_BASE_URL = "http://host.docker.internal:11434/v1"


@dataclass(frozen=True)
class Settings:
    model_map: Mapping[str, str] = field(default_factory=lambda: parse_model_map(DEFAULT_MODEL_MAP))
    upstream_base_url: str = DEFAULT_UPSTREAM_BASE_URL
    # 호출 측 llm-gateway read timeout(10s) 아래 값 (design-conventions §6).
    # 게이트웨이 포기 뒤 업스트림 호출 지속 방지
    upstream_timeout_seconds: float = 9.0
    default_temperature: float = 0.0
    default_seed: int = 42
    # 응답 유실 주입 무응답 유지 시간. 호출 측 timeout 발생 보장 목적으로 의도적 초과 (장애 주입 전용)
    drop_hold_seconds: int = 120
    fault_seed: int | None = None

    @classmethod
    def from_env(cls, env: Mapping[str, str] = os.environ) -> Settings:
        return cls(
            model_map=parse_model_map(env.get("LLM_PROVIDER_MODEL_MAP") or DEFAULT_MODEL_MAP),
            upstream_base_url=env.get("LLM_PROVIDER_UPSTREAM_BASE_URL") or DEFAULT_UPSTREAM_BASE_URL,
            upstream_timeout_seconds=float(env.get("LLM_PROVIDER_UPSTREAM_TIMEOUT_SECONDS") or 9),
            default_seed=int(env.get("LLM_PROVIDER_DEFAULT_SEED") or 42),
            drop_hold_seconds=int(env.get("LLM_PROVIDER_DROP_HOLD_SECONDS") or 120),
            fault_seed=int(env["LLM_PROVIDER_FAULT_SEED"]) if env.get("LLM_PROVIDER_FAULT_SEED") else None,
        )


def parse_model_map(raw: str) -> dict[str, str]:
    """`alias=model,alias=model` 형식 해석. 실제 모델 이름의 `:` 허용."""
    model_map: dict[str, str] = {}
    for entry in raw.split(","):
        if not entry.strip():
            continue
        alias, separator, model = entry.partition("=")
        if not separator or not alias.strip() or not model.strip():
            raise ValueError(f"invalid model map entry: {entry!r}")
        model_map[alias.strip()] = model.strip()
    if not model_map:
        raise ValueError("model map must not be empty")
    return model_map
