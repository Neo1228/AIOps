"""시드 기반 메시지 내용 선택.

- 요청마다 난수 2개 소비(무효 여부, 항목 선택): 무효 비율 변경과 무관하게 같은 시드의 난수 순서 동일
- 무효 입력 종류: target-system.md §6 S01 재현 방법(빈 메시지, 길이 초과, 없는 에이전트) + 공백만 있는 내용
- 종류(kind)는 정답 쪽 집계 전용. 관측 데이터(load.jsonl) 기록 금지 (AGENTS.md R4)
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from enum import StrEnum

MAX_CONTENT_LENGTH = 8000  # contracts/http/chat-api.openapi.yaml SendMessageRequest.content.maxLength

VALID_PROMPTS = (
    "In one sentence, what does an API gateway do?",
    "In one sentence, what is a message queue used for?",
    "In one sentence, what is a database connection pool?",
    "In one sentence, why do services use timeouts?",
    "In one sentence, what is an idempotency key?",
    "In one sentence, what does a load balancer do?",
)


class PayloadKind(StrEnum):
    VALID = "VALID"
    EMPTY_CONTENT = "EMPTY_CONTENT"
    BLANK_CONTENT = "BLANK_CONTENT"
    OVERSIZED_CONTENT = "OVERSIZED_CONTENT"
    UNKNOWN_AGENT = "UNKNOWN_AGENT"


INVALID_KINDS = (
    PayloadKind.EMPTY_CONTENT,
    PayloadKind.BLANK_CONTENT,
    PayloadKind.OVERSIZED_CONTENT,
    PayloadKind.UNKNOWN_AGENT,
)


@dataclass(frozen=True)
class MessagePayload:
    kind: PayloadKind
    content: str


def _validate_ratio(ratio: float) -> float:
    if not 0.0 <= ratio <= 1.0:
        raise ValueError("invalid_ratio must be within 0.0..1.0")
    return ratio


class MessageMix:
    """요청 순서대로 메시지 선택. 같은 시드·같은 비율 → 같은 순서."""

    def __init__(self, seed: int, invalid_ratio: float = 0.0) -> None:
        self._random = random.Random(seed)
        self._invalid_ratio = _validate_ratio(invalid_ratio)

    @property
    def invalid_ratio(self) -> float:
        return self._invalid_ratio

    @invalid_ratio.setter
    def invalid_ratio(self, ratio: float) -> None:
        self._invalid_ratio = _validate_ratio(ratio)

    def next_payload(self) -> MessagePayload:
        invalid_draw = self._random.random()
        pick = self._random.random()
        if invalid_draw < self._invalid_ratio:
            kind = INVALID_KINDS[int(pick * len(INVALID_KINDS))]
            return MessagePayload(kind, _invalid_content(kind))
        return MessagePayload(PayloadKind.VALID, VALID_PROMPTS[int(pick * len(VALID_PROMPTS))])


def _invalid_content(kind: PayloadKind) -> str:
    match kind:
        case PayloadKind.EMPTY_CONTENT:
            return ""
        case PayloadKind.BLANK_CONTENT:
            return "   "
        case PayloadKind.OVERSIZED_CONTENT:
            return "a" * (MAX_CONTENT_LENGTH + 1)
        case PayloadKind.UNKNOWN_AGENT:
            return VALID_PROMPTS[0]
    raise ValueError(f"not an invalid kind: {kind}")
