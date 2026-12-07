from __future__ import annotations

import json

import httpx
from conftest import RecordingUpstream, chat
from fastapi.testclient import TestClient

from llm_provider.app import create_app
from llm_provider.faults import FaultState
from llm_provider.settings import Provider, Settings, parse_model_map


def multi_settings() -> Settings:
    return Settings(
        model_map=parse_model_map("aiops-chat-small=gpt-4o-mini"),
        providers={
            "openai": Provider(
                "openai",
                "https://openai.test/v1",
                parse_model_map("aiops-chat-small=gpt-4o-mini,aiops-chat-large=gpt-4o"),
                "test-key",
                9.0,
            ),
            "local": Provider(
                "local",
                "http://local.test:11434/v1",
                parse_model_map("aiops-chat-small=qwen2.5:1.5b,local-only=qwen2.5:3b"),
                None,
                9.0,
            ),
        },
        default_provider="openai",
    )


def test_alias_routes_to_declared_provider_with_auth_header() -> None:
    upstream = RecordingUpstream()
    app = create_app(multi_settings(), FaultState(), transport=upstream)
    with TestClient(app) as client:
        response = chat(client, model="aiops-chat-large")
    assert response.status_code == 200
    assert str(upstream.requests[-1].url) == "https://openai.test/v1/chat/completions"
    assert upstream.requests[-1].headers["Authorization"] == "Bearer test-key"
    assert json.loads(upstream.requests[-1].content)["model"] == "gpt-4o"
    assert response.headers["X-Upstream-Model"] == "gpt-4o"
    assert response.headers["X-Provider"] == "openai"


def test_default_provider_wins_when_alias_exists_in_both() -> None:
    upstream = RecordingUpstream()
    app = create_app(multi_settings(), FaultState(), transport=upstream)
    with TestClient(app) as client:
        chat(client, model="aiops-chat-small")
        listing = client.get("/v1/models").json()["data"]
    assert str(upstream.requests[-1].url).startswith("https://openai.test/")
    assert [item["id"] for item in listing] == ["aiops-chat-large", "aiops-chat-small", "local-only"]


def test_health_checks_every_provider() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "local.test":
            return httpx.Response(200, json={"data": [{"id": "qwen2.5:1.5b"}]})
        return httpx.Response(200, json={"data": [{"id": "gpt-4o-mini"}, {"id": "gpt-4o"}]})

    upstream = RecordingUpstream()
    upstream.handler = handler
    app = create_app(multi_settings(), FaultState(), transport=upstream)
    with TestClient(app) as client:
        response = client.get("/health/upstream")
    assert response.status_code == 503
    body = response.json()
    assert body["missing_models"] == ["local:qwen2.5:3b"]
    assert body["default_provider"] == "openai"


def test_settings_from_env_registers_providers_and_default_route() -> None:
    settings = Settings.from_env(
        {
            "LLM_PROVIDERS": "openai,ollama",
            "LLM_PROVIDER_DEFAULT": "openai",
            "LLM_PROVIDER_OPENAI_BASE_URL": "https://openai.test/v1",
            "LLM_PROVIDER_OPENAI_API_KEY": "test-key",
            "LLM_PROVIDER_OPENAI_MODEL_MAP": "chat=gpt-4o-mini",
            "LLM_PROVIDER_OLLAMA_BASE_URL": "http://ollama.test/v1",
            "LLM_PROVIDER_OLLAMA_MODEL_MAP": "chat=qwen2.5:1.5b",
        }
    )
    provider, model = settings.route("chat")
    assert (provider.name, model) == ("openai", "gpt-4o-mini")
    assert provider.headers() == {"Authorization": "Bearer test-key"}
    assert settings.aliases == ["chat"]


def test_settings_from_env_requires_base_url() -> None:
    try:
        Settings.from_env({"LLM_PROVIDERS": "openai"})
    except ValueError as exc:
        assert "LLM_PROVIDER_OPENAI_BASE_URL" in str(exc)
    else:
        raise AssertionError("ValueError expected")


def fallback_settings() -> Settings:
    settings = multi_settings()
    return Settings(
        model_map=settings.model_map,
        providers=settings.providers,
        default_provider="openai",
        fallbacks=("local",),
    )


def test_primary_5xx_falls_back_to_local() -> None:
    upstream = RecordingUpstream()
    original = upstream.handler

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "openai.test":
            return httpx.Response(503, json={"error": {"message": "down"}})
        return original(request)

    upstream.handler = handler
    app = create_app(fallback_settings(), FaultState(), transport=upstream)
    with TestClient(app) as client:
        response = chat(client, model="aiops-chat-small")
    assert response.status_code == 200
    assert str(upstream.requests[-1].url).startswith("http://local.test")
    assert response.headers["X-Upstream-Model"] == "qwen2.5:1.5b"
    assert response.headers["X-Provider"] == "local"


def test_primary_connect_error_falls_back_to_local() -> None:
    upstream = RecordingUpstream()
    original = upstream.handler

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "openai.test":
            raise httpx.ConnectError("boom", request=request)
        return original(request)

    upstream.handler = handler
    app = create_app(fallback_settings(), FaultState(), transport=upstream)
    with TestClient(app) as client:
        response = chat(client, model="aiops-chat-small")
    assert response.status_code == 200
    assert str(upstream.requests[-1].url).startswith("http://local.test")


def test_client_error_does_not_fall_back() -> None:
    upstream = RecordingUpstream()
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.host or "")
        return httpx.Response(400, json={"error": {"message": "bad"}})

    upstream.handler = handler
    app = create_app(fallback_settings(), FaultState(), transport=upstream)
    with TestClient(app) as client:
        response = client.post(
            "/v1/chat/completions",
            json={"model": "aiops-chat-small", "messages": [{"role": "user", "content": "hi"}]},
        )
    assert response.status_code == 400
    assert calls == ["openai.test"]


def test_parallel_requests_fall_back_without_shared_state() -> None:
    from concurrent.futures import ThreadPoolExecutor

    upstream = RecordingUpstream()
    original = upstream.handler

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "openai.test":
            return httpx.Response(503, json={"error": {"message": "down"}})
        return original(request)

    upstream.handler = handler
    app = create_app(fallback_settings(), FaultState(), transport=upstream)
    with TestClient(app) as client:

        def send() -> str:
            return chat(client, model="aiops-chat-small").headers["X-Provider"]

        with ThreadPoolExecutor(max_workers=6) as pool:
            providers = list(pool.map(lambda _: send(), range(12)))
    assert providers == ["local"] * 12
