from __future__ import annotations

import asyncio
import json

import httpx

from aiops_experiments.loadgen.adapters.chat_api import UNKNOWN_AGENT_ID, ChatApiMessageSender
from aiops_experiments.loadgen.domain.record import CLIENT_TIMEOUT, CLIENT_TRANSPORT_ERROR
from aiops_experiments.loadgen.domain.workload import MessagePayload, PayloadKind

VALID = MessagePayload(PayloadKind.VALID, "hello")


def _send(handler, payloads: list[MessagePayload]) -> tuple[list, list[httpx.Request]]:
    requests: list[httpx.Request] = []

    def recording(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url.path == "/v1/conversations":
            agent = json.loads(request.content)["agent_id"]
            return httpx.Response(201, json={"conversation_id": f"conv-{agent[-3:]}-{len(requests)}"})
        return handler(request)

    async def scenario() -> list:
        async with httpx.AsyncClient(
            base_url="http://chat.test", transport=httpx.MockTransport(recording)
        ) as c:
            sender = await ChatApiMessageSender.prepare(c, conversation_count=2)
            return [await sender.send(payload) for payload in payloads]

    return asyncio.run(scenario()), requests


def test_send_returns_status_and_problem_code_when_response_is_error() -> None:
    results, _ = _send(
        lambda r: httpx.Response(504, json={"code": "UPSTREAM_TIMEOUT"}, headers={"X-Request-Id": "srv-1"}),
        [VALID],
    )

    assert (results[0].status, results[0].error_code, results[0].request_id) == (
        504,
        "UPSTREAM_TIMEOUT",
        "srv-1",
    )


def test_send_returns_no_error_code_when_response_is_created() -> None:
    results, requests = _send(lambda r: httpx.Response(201, json={}), [VALID])

    assert (results[0].status, results[0].error_code) == (201, None)
    message_request = requests[-1]
    assert message_request.headers["Idempotency-Key"]
    assert results[0].request_id == message_request.headers["X-Request-Id"]


def test_send_records_client_error_code_when_transport_fails() -> None:
    def timeout(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    def refused(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    assert _send(timeout, [VALID])[0][0].error_code == CLIENT_TIMEOUT
    assert _send(refused, [VALID])[0][0].status is None
    assert _send(refused, [VALID])[0][0].error_code == CLIENT_TRANSPORT_ERROR


def test_send_uses_unknown_agent_conversation_when_kind_is_unknown_agent() -> None:
    payloads = [VALID, VALID, VALID, MessagePayload(PayloadKind.UNKNOWN_AGENT, "hi")]
    _, requests = _send(lambda r: httpx.Response(201, json={}), payloads)

    creations = [json.loads(r.content)["agent_id"] for r in requests if r.url.path == "/v1/conversations"]
    message_paths = [r.url.path for r in requests if r.url.path.endswith("/messages")]
    assert creations[-1] == UNKNOWN_AGENT_ID
    assert message_paths[0] == message_paths[2] != message_paths[1]
    assert f"-{UNKNOWN_AGENT_ID[-3:]}-" in message_paths[3]
