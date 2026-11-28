"""SSM Parameter Store 파라미터 이력 읽기 (읽기 전용: `GetParametersByPath`, `GetParameterHistory`).

- AWS JSON 1.1 HTTP API(`X-Amz-Target: AmazonSSM.<동작>`)를 표준 라이브러리 urllib로 호출: 새 의존성 0건 (R13).
  대상 = 로컬 Floci(AWS 에뮬레이터) 한정, 요청 서명 생략 (실험 실행기 SSM 접근과 같은 방식)
- 버전 1개 = 변경 1건. 이전 값 = 직전 버전 값, 보존 범위의 첫 버전은 null(생성 또는 범위 밖 이전 버전)
- 변경 주체: `LastModifiedUser`, 없으면 null. 대상 서비스: 경로 규칙 밖 이름은 제외
- Floci 2.5.0 실측: 이력은 최근 버전 일부만 보존(버전 25인 파라미터의 반환 이력 = 21~25, 5건) →
  보존 범위 밖 변경은 실행별 변경 기록(`changes.jsonl`)으로 보완. 실행마다 수집 권장
"""

import json
import urllib.request
import uuid
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from typing import Any

from incident_intelligence.change_tracking.domain.change import (
    ChangeEvent,
    ChangeKind,
    ChangeSource,
    target_service_of,
)

DEFAULT_PATH = "/aiops/target/"
AWS_JSON_CONTENT_TYPE = "application/x-amz-json-1.1"
TARGET_PREFIX = "AmazonSSM."
SOURCE_REF = "ssm:GetParameterHistory"
TIMEOUT_SECONDS = 5.0

Opener = Callable[..., Any]


class SsmParameterHistoryReader:
    def __init__(
        self,
        endpoint_url: str,
        path: str = DEFAULT_PATH,
        opener: Opener = urllib.request.urlopen,
        new_id: Callable[[], uuid.UUID] = uuid.uuid4,
    ) -> None:
        self._endpoint_url = endpoint_url.rstrip("/") + "/"
        self._path = path
        self._opener = opener
        self._new_id = new_id

    def read_changes(self) -> list[ChangeEvent]:
        changes = []
        for name in sorted(self._parameter_names()):
            service = target_service_of(name)
            if service is None:
                continue
            versions = sorted(self._history(name), key=lambda entry: int(entry["Version"]))
            previous: str | None = None
            for entry in versions:
                value = str(entry["Value"])
                user = entry.get("LastModifiedUser")
                changes.append(
                    ChangeEvent(
                        change_id=self._new_id(),
                        kind=ChangeKind.SSM_PARAMETER,
                        target_service=service,
                        key=name,
                        previous_value=previous,
                        new_value=value,
                        version=int(entry["Version"]),
                        changed_at=datetime.fromtimestamp(float(entry["LastModifiedDate"]), UTC),
                        actor=str(user) if user else None,
                        source=ChangeSource.SSM_PARAMETER_HISTORY,
                        source_ref=SOURCE_REF,
                    )
                )
                previous = value
        return changes

    def _parameter_names(self) -> Iterator[str]:
        body: dict[str, Any] = {"Path": self._path, "Recursive": True}
        for page in self._pages("GetParametersByPath", body):
            for parameter in page.get("Parameters", []):
                yield str(parameter["Name"])

    def _history(self, name: str) -> Iterator[dict[str, Any]]:
        for page in self._pages("GetParameterHistory", {"Name": name}):
            yield from page.get("Parameters", [])

    def _pages(self, action: str, body: dict[str, Any]) -> Iterator[dict[str, Any]]:
        token: str | None = None
        while True:
            page = self._call(action, {**body, "NextToken": token} if token else body)
            yield page
            token = page.get("NextToken")
            if not token:
                return

    def _call(self, action: str, body: dict[str, Any]) -> dict[str, Any]:
        request = urllib.request.Request(
            self._endpoint_url,
            data=json.dumps(body).encode("utf-8"),
            headers={"X-Amz-Target": TARGET_PREFIX + action, "Content-Type": AWS_JSON_CONTENT_TYPE},
            method="POST",
        )
        try:
            with self._opener(request, timeout=TIMEOUT_SECONDS) as response:
                return json.loads(response.read().decode("utf-8"))
        except OSError as error:  # urllib.error.URLError·HTTPError 포함
            raise ConnectionError(f"SSM {action} 요청 실패: {error}") from error
