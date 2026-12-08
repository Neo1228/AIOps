"""오류 Event 선택·분류 규칙 (일반 코드, AGENTS.md R5).

| 원본 | 선택 조건 |
| --- | --- |
| 서비스 로그 | level WARN·ERROR 계열 또는 error_code 존재 |
| 부하 결과 | HTTP status ≥ 400 또는 error_code 존재(전송 실패 포함) |

category: HTTP status 우선(4xx 정책 거절, 5xx 시스템 장애), 없으면 오류 코드 목록(contracts/http/common.yaml
`ErrorCode`), 목록 밖이면 None.
"""

import re
from collections.abc import Callable, Mapping
from typing import Any
from uuid import UUID

from incident_intelligence.ingestion.domain.event import ErrorCategory, Event
from incident_intelligence.ingestion.domain.log_line import ServiceLogEntry, parse_timestamp

ERROR_LEVELS = frozenset({"WARN", "WARNING", "ERROR", "CRITICAL", "FATAL"})
LOAD_GENERATOR_SERVICE = "load-generator"

# contracts/http/common.yaml ErrorCode 주석의 category 구분
POLICY_REJECTION_CODES = frozenset(
    {
        "INVALID_REQUEST",
        "INVALID_MESSAGE",
        "CONVERSATION_NOT_FOUND",
        "ATTACHMENT_NOT_FOUND",
        "ATTACHMENT_LIMIT_EXCEEDED",
        "INVALID_ATTACHMENT",
        "AGENT_NOT_FOUND",
        "AGENT_RUN_NOT_FOUND",
        "RESERVATION_NOT_FOUND",
        "WORKSPACE_NOT_FOUND",
        "MODEL_NOT_FOUND",
        "TOOL_NOT_FOUND",
        "IDEMPOTENCY_REQUEST_IN_PROGRESS",
        "ILLEGAL_STATUS_TRANSITION",
        "IDEMPOTENCY_KEY_REUSED",
        "INVALID_TOOL_INPUT",
        "TOOL_SELECTION_REJECTED",
        "QUOTA_EXCEEDED",
    }
)
SYSTEM_FAILURE_CODES = frozenset(
    {
        "AGENT_RUN_INCOMPLETE",
        "INTERNAL_ERROR",
        "UPSTREAM_UNAVAILABLE",
        "TOOL_EXECUTION_FAILED",
        "UPSTREAM_TIMEOUT",
        "TOOL_EXECUTION_TIMEOUT",
        "OUTCOME_UNRESOLVED",
    }
)

# 정규화된 Java·Python 예외 클래스 이름 (패키지 경로 포함 가능)
EXCEPTION_CLASS = re.compile(r"\b((?:[A-Za-z_]\w*\.)*[A-Z]\w*(?:Exception|Error))\b")

EventIdFactory = Callable[[], UUID]


def category_of(error_code: str | None, http_status: int | None) -> ErrorCategory | None:
    if http_status is not None:
        if 400 <= http_status < 500:
            return ErrorCategory.POLICY_REJECTION
        if http_status >= 500:
            return ErrorCategory.SYSTEM_FAILURE
    if error_code in POLICY_REJECTION_CODES:
        return ErrorCategory.POLICY_REJECTION
    if error_code in SYSTEM_FAILURE_CODES:
        return ErrorCategory.SYSTEM_FAILURE
    return None


def is_error_log(level: str | None, error_code: str | None) -> bool:
    return (level or "").upper() in ERROR_LEVELS or bool(error_code)


def is_error_response(http_status: int | None, error_code: str | None) -> bool:
    return (http_status is not None and http_status >= 400) or bool(error_code)


def exception_class_of(fields: Mapping[str, Any]) -> str | None:
    """`exception`·`stack_trace` 필드 우선, 없으면 메시지 안의 예외 클래스 이름."""
    for key in ("exception", "stack_trace", "exc_info", "message"):
        value = fields.get(key)
        if not isinstance(value, str) or not value:
            continue
        match = EXCEPTION_CLASS.search(value)
        if match is not None:
            return match.group(1)
    return None


def _text(fields: Mapping[str, Any], *keys: str) -> str | None:
    for key in keys:
        value = fields.get(key)
        if value is not None and str(value) != "":
            return str(value)
    return None


def event_from_log_entry(
    entry: ServiceLogEntry, run_id: str, source: str, new_id: EventIdFactory
) -> Event | None:
    """선택 조건 불충족이면 None."""
    fields = entry.fields
    level = _text(fields, "level", "levelname", "severity")
    error_code = _text(fields, "error_code")
    if not is_error_log(level, error_code):
        return None
    timestamp = _text(fields, "@timestamp", "timestamp", "time")
    observed_at = parse_timestamp(timestamp) if timestamp else entry.collected_at
    if observed_at is None:
        return None
    return Event(
        event_id=new_id(),
        run_id=run_id,
        source=source,
        observed_at=observed_at,
        service=entry.service,
        message=_text(fields, "message", "msg") or "",
        level=level.upper() if level else None,
        logger=_text(fields, "logger_name", "logger", "name"),
        error_code=error_code,
        category=category_of(error_code, None),
        trace_id=_text(fields, "trace_id"),
        exception_class=exception_class_of(fields),
    )


def event_from_load_record(
    record: Mapping[str, Any], run_id: str, source: str, new_id: EventIdFactory
) -> Event | None:
    """엣지 응답 1건. 메시지 본문 미보유라 상태 코드·오류 코드로 메시지 구성."""
    status = record.get("status")
    http_status = int(status) if status is not None else None
    error_code = _text(record, "error_code")
    if not is_error_response(http_status, error_code):
        return None
    timestamp = _text(record, "ts")
    if timestamp is None:
        return None
    message = f"http_response status={http_status}" if http_status is not None else "http_response no_status"
    return Event(
        event_id=new_id(),
        run_id=run_id,
        source=source,
        observed_at=parse_timestamp(timestamp),
        service=LOAD_GENERATOR_SERVICE,
        message=message,
        error_code=error_code,
        category=category_of(error_code, http_status),
        http_status=http_status,
    )
