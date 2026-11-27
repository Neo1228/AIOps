from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from aiops_experiments.loadgen.adapters.chat_api import (
    LOW_QUOTA_WORKSPACE_ID,
    UNKNOWN_AGENT_ID,
    ChatApiMessageSender,
)
from aiops_experiments.loadgen.domain.record import CLIENT_TIMEOUT, CLIENT_TRANSPORT_ERROR
from aiops_experiments.loadgen.domain.workload import MessagePayload, PayloadKind

VALID = MessagePayload(PayloadKind.VALID, "hello")


def _send(
    handler, payloads: list[MessagePayload], low_quota_workspace_id: str | None = None
) -> tuple[list, list[httpx.Request]]:
    requests: list[httpx.Request] = []

    def recording(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url.path == "/v1/conversations":
            body = json.loads(request.content)
            conversation = f"conv-{body['workspace_id'][-3:]}-{body['agent_id'][-3:]}-{len(requests)}"
            return httpx.Response(201, json={"conversation_id": conversation})
        return handler(request)

    async def scenario() -> list:
        async with httpx.AsyncClient(
            base_url="http://chat.test", transport=httpx.MockTransport(recording)
        ) as c:
            sender = await ChatApiMessageSender.prepare(
                c, conversation_count=2, low_quota_workspace_id=low_quota_workspace_id
            )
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


def test_send_uses_low_quota_conversation_when_kind_is_low_quota_workspace() -> None:
    payloads = [VALID, MessagePayload(PayloadKind.LOW_QUOTA_WORKSPACE, "hi"), VALID]
    _, requests = _send(lambda r: httpx.Response(201, json={}), payloads, LOW_QUOTA_WORKSPACE_ID)

    creations = [json.loads(r.content)["workspace_id"] for r in requests if r.url.path == "/v1/conversations"]
    message_paths = [r.url.path for r in requests if r.url.path.endswith("/messages")]
    assert creations.count(LOW_QUOTA_WORKSPACE_ID) == 1
    assert f"-{LOW_QUOTA_WORKSPACE_ID[-3:]}-" in message_paths[1]
    assert f"-{LOW_QUOTA_WORKSPACE_ID[-3:]}-" not in message_paths[0] + message_paths[2]


def test_prepare_skips_low_quota_conversation_when_not_requested() -> None:
    _, requests = _send(lambda r: httpx.Response(201, json={}), [VALID])

    creations = [json.loads(r.content)["workspace_id"] for r in requests if r.url.path == "/v1/conversations"]
    assert LOW_QUOTA_WORKSPACE_ID not in creations


def test_send_refuses_low_quota_payload_when_conversation_not_prepared() -> None:
    with pytest.raises(ValueError, match="low-quota"):
        _send(lambda r: httpx.Response(201, json={}), [MessagePayload(PayloadKind.LOW_QUOTA_WORKSPACE, "hi")])
