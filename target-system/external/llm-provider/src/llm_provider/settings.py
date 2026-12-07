"""환경 변수 기반 설정 — 다중 LLM 제공자(OpenAI 호환)."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass, field

DEFAULT_MODEL_MAP = "aiops-chat-small=qwen2.5:1.5b,aiops-chat-large=qwen2.5:3b"
DEFAULT_UPSTREAM_BASE_URL = "http://host.docker.internal:11435/v1"
DEFAULT_PROVIDER = "ollama"


@dataclass(frozen=True)
class Provider:
    """OpenAI 호환 제공자 1개. 모델 별칭 → 실제 모델 이름."""

    name: str
    base_url: str
    model_map: Mapping[str, str]
    api_key: str | None = None
    timeout_seconds: float = 9.0

    def headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}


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
    providers: Mapping[str, Provider] = field(default_factory=dict)
    default_provider: str = DEFAULT_PROVIDER
    fallbacks: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not self.providers:
            object.__setattr__(
                self,
                "providers",
                {
                    DEFAULT_PROVIDER: Provider(
                        DEFAULT_PROVIDER,
                        self.upstream_base_url,
                        self.model_map,
                        None,
                        self.upstream_timeout_seconds,
                    )
                },
            )
        if self.default_provider not in self.providers:
            raise ValueError(f"default provider not found: {self.default_provider}")
        unknown = set(self.fallbacks) - set(self.providers)
        if unknown:
            raise ValueError(f"fallback providers not found: {', '.join(sorted(unknown))}")
        if not self.model_map:
            object.__setattr__(self, "model_map", self.providers[self.default_provider].model_map)

    @property
    def aliases(self) -> list[str]:
        return sorted({alias for provider in self.providers.values() for alias in provider.model_map})

    def route(self, alias: str) -> tuple[Provider, str] | None:
        """별칭 → 기본 제공자·모델. 기본 제공자에 없으면 다른 제공자 선언 순서."""
        order = [self.default_provider, *sorted(set(self.providers) - {self.default_provider})]
        for name in order:
            model = self.providers[name].model_map.get(alias)
            if model is not None:
                return self.providers[name], model
        return None

    def candidates(self, alias: str) -> list[tuple[Provider, str]]:
        """시도 순서: 기본 제공자 → fallback 목록 중 별칭 보유 제공자."""
        primary = self.route(alias)
        if primary is None:
            return []
        ordered = [primary]
        for name in self.fallbacks:
            model = self.providers[name].model_map.get(alias)
            if model is not None and self.providers[name].name != primary[0].name:
                ordered.append((self.providers[name], model))
        return ordered

    @classmethod
    def from_env(cls, env: Mapping[str, str] = os.environ) -> Settings:
        providers = _providers_from_env(env)
        default = env.get("LLM_PROVIDER_DEFAULT") or DEFAULT_PROVIDER
        if not providers:
            model_map = parse_model_map(env.get("LLM_PROVIDER_MODEL_MAP") or DEFAULT_MODEL_MAP)
            providers = {
                DEFAULT_PROVIDER: Provider(
                    DEFAULT_PROVIDER,
                    env.get("LLM_PROVIDER_UPSTREAM_BASE_URL") or DEFAULT_UPSTREAM_BASE_URL,
                    model_map,
                    None,
                    float(env.get("LLM_PROVIDER_UPSTREAM_TIMEOUT_SECONDS") or 9),
                )
            }
            default = DEFAULT_PROVIDER
        primary = providers.get(default) or next(iter(providers.values()))
        return cls(
            model_map=primary.model_map,
            upstream_base_url=primary.base_url,
            upstream_timeout_seconds=primary.timeout_seconds,
            default_seed=int(env.get("LLM_PROVIDER_DEFAULT_SEED") or 42),
            drop_hold_seconds=int(env.get("LLM_PROVIDER_DROP_HOLD_SECONDS") or 120),
            fault_seed=int(env["LLM_PROVIDER_FAULT_SEED"]) if env.get("LLM_PROVIDER_FAULT_SEED") else None,
            providers=providers,
            default_provider=primary.name,
            fallbacks=tuple(
                name.strip() for name in (env.get("LLM_PROVIDER_FALLBACKS") or "").split(",") if name.strip()
            ),
        )


def _providers_from_env(env: Mapping[str, str]) -> dict[str, Provider]:
    raw = env.get("LLM_PROVIDERS", "")
    names = [name.strip() for name in raw.split(",") if name.strip()]
    providers: dict[str, Provider] = {}
    for name in names:
        prefix = f"LLM_PROVIDER_{name.upper().replace('-', '_')}"
        base_url = env.get(f"{prefix}_BASE_URL")
        if not base_url:
            raise ValueError(f"{prefix}_BASE_URL is required")
        model_map = parse_model_map(env.get(f"{prefix}_MODEL_MAP") or DEFAULT_MODEL_MAP)
        providers[name] = Provider(
            name=name,
            base_url=base_url,
            model_map=model_map,
            api_key=env.get(f"{prefix}_API_KEY") or None,
            timeout_seconds=float(env.get(f"{prefix}_TIMEOUT_SECONDS") or 9),
        )
    return providers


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
