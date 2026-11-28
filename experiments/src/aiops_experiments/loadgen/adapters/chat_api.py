"""chat-api 메시지 송신 (contracts/http/chat-api.openapi.yaml)."""

from __future__ import annotations

import uuid
from collections.abc import Sequence

import httpx

from aiops_experiments.loadgen.domain.record import CLIENT_TIMEOUT, CLIENT_TRANSPORT_ERROR, SendResult
from aiops_experiments.loadgen.domain.workload import MessagePayload, PayloadKind

# infra/README.md 시드: 기본 워크스페이스, 툴 없는 에이전트(assistant-plain, max_steps 1)
DEFAULT_WORKSPACE_ID = "00000000-0000-4000-8000-000000000001"
DEFAULT_AGENT_ID = "00000000-0000-4000-8000-000000000102"
# 시드에 없는 에이전트. 대화 생성은 에이전트 존재를 확인하지 않음 → 메시지 송신 시 404 AGENT_NOT_FOUND
UNKNOWN_AGENT_ID = "00000000-0000-4000-8000-0000000001ff"
# 소량 한도 워크스페이스(쿼터 1,000 토큰 < assistant-plain 예약 2,000 토큰) → 메시지 송신 시 429 QUOTA_EXCEEDED.
# 예약 거절은 사용량 미변경 → 실행 간 상태 누적 없음 (infra/README.md 워크스페이스 시드)
LOW_QUOTA_WORKSPACE_ID = "00000000-0000-4000-8000-000000000002"
# chat-api → agent-orchestrator read timeout(25초, infra/README.md SSM 표)보다 긴 값.
# 실행기가 정답 파일 `load.client_timeout_seconds`에 기록 → 평가기 정답 구간 유예 (docs/guides/evaluation.md §2)
DEFAULT_TIMEOUT_SECONDS = 30.0
DEFAULT_CONVERSATION_COUNT = 8
# 연결 수 상한 없음: 연결 풀 대기가 열린 루프 발사를 막는 상황(coordinated omission) 방지
CONNECTION_LIMITS = httpx.Limits(max_connections=None, max_keepalive_connections=20)


class ChatApiError(RuntimeError):
    pass


async def create_conversation(client: httpx.AsyncClient, workspace_id: str, agent_id: str) -> str:
    response = await client.post(
        "/v1/conversations",
        json={"workspace_id": workspace_id, "agent_id": agent_id},
        headers={"Idempotency-Key": str(uuid.uuid4())},
    )
    if response.status_code != 201:
        raise ChatApiError(f"conversation creation failed: {response.status_code} {response.text[:200]}")
    return str(response.json()["conversation_id"])


class ChatApiMessageSender:
    """대화 풀을 순환하며 메시지 송신. 없는 에이전트 대화는 UNKNOWN_AGENT 입력 전용,
    소량 한도 워크스페이스 대화는 LOW_QUOTA_WORKSPACE 입력 전용(준비 시 요청한 경우만 생성)."""

    def __init__(
        self,
        client: httpx.AsyncClient,
        conversations: Sequence[str],
        unknown_agent_conversation: str,
        low_quota_conversation: str | None = None,
    ):
        if not conversations:
            raise ValueError("at least one conversation required")
        self._client = client
        self._conversations = tuple(conversations)
        self._unknown_agent_conversation = unknown_agent_conversation
        self._low_quota_conversation = low_quota_conversation
        self._next = 0

    @classmethod
    async def prepare(
        cls,
        client: httpx.AsyncClient,
        workspace_id: str = DEFAULT_WORKSPACE_ID,
        agent_id: str = DEFAULT_AGENT_ID,
        conversation_count: int = DEFAULT_CONVERSATION_COUNT,
        low_quota_workspace_id: str | None = None,
    ) -> ChatApiMessageSender:
        conversations = [
            await create_conversation(client, workspace_id, agent_id) for _ in range(conversation_count)
        ]
        unknown = await create_conversation(client, workspace_id, UNKNOWN_AGENT_ID)
        low_quota = (
            await create_conversation(client, low_quota_workspace_id, agent_id)
            if low_quota_workspace_id is not None
            else None
        )
        return cls(client, conversations, unknown, low_quota)

    def _conversation_for(self, payload: MessagePayload) -> str:
        if payload.kind is PayloadKind.UNKNOWN_AGENT:
            return self._unknown_agent_conversation
        if payload.kind is PayloadKind.LOW_QUOTA_WORKSPACE:
            if self._low_quota_conversation is None:
                raise ValueError("low-quota workspace conversation not prepared")
            return self._low_quota_conversation
        conversation = self._conversations[self._next % len(self._conversations)]
        self._next += 1
        return conversation

    async def send(self, payload: MessagePayload) -> SendResult:
        request_id = str(uuid.uuid4())
        try:
            response = await self._client.post(
                f"/v1/conversations/{self._conversation_for(payload)}/messages",
                json={"content": payload.content},
                headers={"Idempotency-Key": str(uuid.uuid4()), "X-Request-Id": request_id},
            )
        except httpx.TimeoutException:
            return SendResult(None, CLIENT_TIMEOUT, request_id)
        except httpx.HTTPError:  # 전송 오류·응답 해석 오류
            return SendResult(None, CLIENT_TRANSPORT_ERROR, request_id)
        return SendResult(
            response.status_code,
            _error_code(response),
            response.headers.get("X-Request-Id", request_id),
        )


def _error_code(response: httpx.Response) -> str | None:
    if response.status_code < 400:
        return None
    try:
        body = response.json()
    except ValueError:
        return None
    code = body.get("code") if isinstance(body, dict) else None
    return code if isinstance(code, str) else None
