"""정답 파일·`run.json`·`load.jsonl`의 ISO-8601 시각 해석 (프로젝트 공통 규칙, 시험 벡터: contracts/fixtures/iso8601-timestamps.json).

- `Z`·`z` = UTC, 소수 초 7자리 이상(나노초)은 마이크로초로 절삭
- 시간대 없는 값 = UTC (호스트 시간대로 해석 금지)
- 결과: UTC 시각
"""

from __future__ import annotations

import re
from datetime import UTC, datetime

_FRACTION = re.compile(r"\.(\d+)")


def parse_timestamp(text: str) -> datetime:
    value = text.strip().replace("Z", "+00:00").replace("z", "+00:00")
    value = _FRACTION.sub(lambda m: "." + m.group(1)[:6].ljust(6, "0"), value, count=1)
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)
