"""조치 실행기: 대상 시스템 운영 수단 호출 (HTTP 운영 API, SSM 파라미터). 표준 라이브러리 urllib, 새 의존성 0건.

- HTTP: `<endpoint URL><path>` method 호출, 2xx = 성공
- SSM: AWS JSON 1.1 HTTP API(`GetParameter`, `PutParameter` Overwrite). 대상 = 로컬 Floci 한정, 요청 서명 생략
  (`change_tracking.adapters.ssm_parameter_history`와 같은 방식). ssm-put은 조치 전 값을 saved에 보관 → ssm-restore 입력

대상 = 대상 시스템 운영 수단 (설정 저장소·운영 API). 장애 주입 관리 API 호출 금지 (make lint-guardrails, R4).
"""

import json
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping
from typing import Any

from incident_intelligence.remediation.adapters.runbook_catalog import SSM_ENDPOINT
from incident_intelligence.remediation.application.ports import StepResult
from incident_intelligence.remediation.domain.runbook import Check, Step, StepKind

TIMEOUT_SECONDS = 10.0
AWS_JSON_CONTENT_TYPE = "application/x-amz-json-1.1"
TARGET_PREFIX = "AmazonSSM."
SAVED_PREFIX = "previous:"

Opener = Callable[..., Any]


class TargetActions:
    def __init__(self, endpoints: Mapping[str, str], opener: Opener = urllib.request.urlopen) -> None:
        self._endpoints = {name: url.rstrip("/") for name, url in endpoints.items()}
        self._opener = opener

    def run(self, step: Step, saved: Mapping[str, str]) -> StepResult:
        try:
            match step.kind:
                case StepKind.HTTP:
                    return self._http(step)
                case StepKind.SSM_PUT:
                    assert step.parameter is not None and step.value is not None
                    previous = self._get_parameter(step.parameter)
                    self._put_parameter(step.parameter, step.value)
                    return StepResult(
                        True,
                        f"{step.parameter}: {previous} → {step.value}",
                        {SAVED_PREFIX + step.parameter: previous},
                    )
                case StepKind.SSM_RESTORE:
                    assert step.parameter is not None
                    previous = saved.get(SAVED_PREFIX + step.parameter)
                    if previous is None:
                        return StepResult(False, f"{step.parameter}: 조치 전 값 없음")
                    self._put_parameter(step.parameter, previous)
                    return StepResult(True, f"{step.parameter} → {previous}")
        except (OSError, ValueError, KeyError) as error:  # urllib.error.URLError·HTTPError 포함
            return StepResult(False, f"{type(error).__name__}: {error}")

    def check(self, check: Check) -> bool:
        return self._get_parameter(check.parameter) != check.differs_from

    def _http(self, step: Step) -> StepResult:
        url = self._endpoints[step.endpoint or ""] + (step.path or "")
        request = urllib.request.Request(url, method=step.method)
        try:
            with self._opener(request, timeout=TIMEOUT_SECONDS) as response:
                status = response.status
        except urllib.error.HTTPError as error:
            status = error.code
        return StepResult(200 <= status < 300, f"{step.method} {url} → {status}")

    def _get_parameter(self, name: str) -> str:
        return str(self._ssm("GetParameter", {"Name": name})["Parameter"]["Value"])

    def _put_parameter(self, name: str, value: str) -> None:
        self._ssm("PutParameter", {"Name": name, "Value": value, "Type": "String", "Overwrite": True})

    def _ssm(self, action: str, body: Mapping[str, Any]) -> dict[str, Any]:
        request = urllib.request.Request(
            self._endpoints[SSM_ENDPOINT] + "/",
            data=json.dumps(body).encode("utf-8"),
            headers={"X-Amz-Target": TARGET_PREFIX + action, "Content-Type": AWS_JSON_CONTENT_TYPE},
            method="POST",
        )
        with self._opener(request, timeout=TIMEOUT_SECONDS) as response:
            return json.loads(response.read().decode("utf-8") or "{}")
