"""a4 Incident 문서: Incident 시간 범위의 전 서비스 WARN·ERROR 로그 메시지 (PROJECT.md §6.2 A4 텍스트 검색 입력).

| 항목 | 규칙 |
| --- | --- |
| 시간 범위 | Incident 첫 Event − `DOCUMENT_MARGIN` ~ 마지막 Event + `DOCUMENT_MARGIN` (같은 실행) |
| 대상 Event | 서비스 로그 중 level WARN·ERROR 계열 (부하 결과·INFO 오류 코드 줄 제외) |
| 줄 형식 | `svc_<서비스> <정규화 메시지>` (서비스 토큰: 하위 서비스 로그 출처 구분) |
| 중복 | 같은 줄은 처음 1회만 (요청량에 비례하는 반복 줄이 점수를 좌우하지 않도록, tsvector 단어별 위치 상한 256 회피) |

정규화는 지문과 같은 `normalize_message` (UUID·시각·16진 ID·숫자 치환).
"""

import re
from collections.abc import Iterable
from datetime import datetime, timedelta

from incident_intelligence.correlation.domain.fingerprint import normalize_message
from incident_intelligence.ingestion.domain.event import Event
from incident_intelligence.ingestion.domain.selection import ERROR_LEVELS

DOCUMENT_MARGIN = timedelta(seconds=1)
NON_WORD = re.compile(r"\W+")


def service_token(service: str) -> str:
    return "svc_" + NON_WORD.sub("_", service).strip("_")


def incident_document(run_events: Iterable[Event], first: datetime, last: datetime) -> str:
    """같은 실행 Event 중 시간 범위 안 WARN·ERROR 로그 고유 줄. 해당 줄 없으면 빈 문자열."""
    start, end = first - DOCUMENT_MARGIN, last + DOCUMENT_MARGIN
    lines = (
        f"{service_token(event.service)} {normalize_message(event.message)}"
        for event in run_events
        if (event.level or "").upper() in ERROR_LEVELS and start <= event.observed_at <= end
    )
    return "\n".join(dict.fromkeys(lines))
