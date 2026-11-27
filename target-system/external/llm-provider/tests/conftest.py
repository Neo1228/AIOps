from __future__ import annotations

import json
from collections.abc import Callable, Iterator

import httpx
import pytest
from fastapi.testclient import TestClient

from llm_provider.app import create_app
from llm_provider.faults import FaultState
from llm_provider.settings import Settings, parse_model_map

UPSTREAM_BASE_URL = "http://upstream.test:11434/v1"


class ManualClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


class RecordingUpstream(httpx.AsyncBaseTransport):
    """업스트림 테스트 대역. 받은 요청 기록, handler 결과 반환."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.handler: Callable[[httpx.Request], httpx.Response] = fixed_completion

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        await request.aread()
        self.requests.append(request)
        return self.handler(request)

    def last_json(self) -> dict:
        return json.loads(self.requests[-1].content)


def fixed_completion(request: httpx.Request) -> httpx.Response:
    if request.url.path.endswith("/models"):
        return httpx.Response(
            200, json={"object": "list", "data": [{"id": "qwen2.5:1.5b"}, {"id": "qwen2.5:3b"}]}
        )
    body = json.loads(request.content)
    return httpx.Response(
        200,
        json={
            "id": "chatcmpl-1",
            "object": "chat.completion",
            "created": 1_700_000_000,
            "model": body["model"],
            "choices": [
                {"index": 0, "message": {"role": "assistant", "content": "hello"}, "finish_reason": "stop"}
            ],
            "usage": {"prompt_tokens": 7, "completion_tokens": 2, "total_tokens": 9},
        },
    )


@pytest.fixture
def clock() -> ManualClock:
    return ManualClock()


@pytest.fixture
def slept() -> list[float]:
    return []


@pytest.fixture
def upstream() -> RecordingUpstream:
    return RecordingUpstream()


@pytest.fixture
def settings() -> Settings:
    return Settings(
        model_map=parse_model_map("aiops-chat-small=qwen2.5:1.5b,aiops-chat-large=qwen2.5:3b"),
        upstream_base_url=UPSTREAM_BASE_URL,
        default_seed=42,
        drop_hold_seconds=5,
    )


@pytest.fixture
def client(
    settings: Settings, clock: ManualClock, slept: list[float], upstream: RecordingUpstream
) -> Iterator[TestClient]:
    async def recording_sleep(seconds: float) -> None:
        slept.append(seconds)

    app = create_app(settings, FaultState(clock=clock, seed=7), sleep=recording_sleep, transport=upstream)
    with TestClient(app) as test_client:
        yield test_client


def chat(client: TestClient, model: str = "aiops-chat-small", **extra):
    return client.post(
        "/v1/chat/completions",
        json={"model": model, "messages": [{"role": "user", "content": "hi"}], **extra},
    )
