"""실행 산출물 원본 줄 해석.

- 서비스 로그: `docker compose logs` 형식 `<container>  | <timestamp> <body>`. body는 JSON 객체(P0-11 이후)
  또는 일반 텍스트(P0-11 이전 실행, PR #102 이전 llm-provider uvicorn 접근 로그). 일반 텍스트 줄은 해석 불가(None)
- 부하 결과: `load.jsonl` 1줄 = 엣지 응답 1건(`ts`, `status`, `error_code`, `request_id`)
"""

import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

COMPOSE_PREFIX = re.compile(r"^(?P<container>[A-Za-z0-9][\w.-]*)\s+\|\s?(?P<rest>.*)$")
LEADING_TIMESTAMP = re.compile(r"^(?P<timestamp>\d{4}-\d{2}-\d{2}T\S+)\s+(?P<body>.*)$")
REPLICA_SUFFIX = re.compile(r"-\d+$")
FRACTION = re.compile(r"\.(\d+)")


def parse_timestamp(text: str) -> datetime:
    """ISO-8601 시각. 나노초는 마이크로초로 절삭, 시간대 없는 값은 UTC."""
    value = text.strip().replace("Z", "+00:00").replace("z", "+00:00")
    value = FRACTION.sub(lambda m: "." + m.group(1)[:6].ljust(6, "0"), value, count=1)
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def service_of_container(container: str) -> str:
    """Compose 컨테이너 이름의 복제 번호 제거: `chat-api-1` → `chat-api`."""
    return REPLICA_SUFFIX.sub("", container)


@dataclass(frozen=True)
class ServiceLogEntry:
    """JSON 서비스 로그 1줄."""

    service: str
    collected_at: datetime | None
    fields: dict[str, Any]


def parse_service_log_line(line: str, default_service: str) -> ServiceLogEntry | None:
    """JSON 객체 body가 아니면 None (해석 불가 줄)."""
    text = line.rstrip("\r\n")
    service = default_service
    collected_at: datetime | None = None
    prefix = COMPOSE_PREFIX.match(text)
    if prefix is not None:
        service = service_of_container(prefix["container"])
        text = prefix["rest"]
    stamped = LEADING_TIMESTAMP.match(text)
    if stamped is not None:
        try:
            collected_at = parse_timestamp(stamped["timestamp"])
            text = stamped["body"]
        except ValueError:
            collected_at = None
    text = text.strip()
    if not text.startswith("{"):
        return None
    try:
        fields = json.loads(text)
    except json.JSONDecodeError:
        return None
    if not isinstance(fields, dict):
        return None
    return ServiceLogEntry(service=service, collected_at=collected_at, fields=fields)


def parse_load_record(line: str) -> dict[str, Any] | None:
    """`load.jsonl` 1줄. JSON 객체가 아니면 None."""
    try:
        record = json.loads(line)
    except json.JSONDecodeError:
        return None
    return record if isinstance(record, dict) else None
