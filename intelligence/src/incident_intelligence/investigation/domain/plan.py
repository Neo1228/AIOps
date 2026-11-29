"""Planner 출력: 원인 가설과 조사 계획 (LLM 출력, JSON Schema 검증).

- safe: `parse_strict` — JSON 1개(앞뒤 공백·코드 울타리만 허용) + 스키마 통과만 채택. 위반 사유는 재요청 문구에 사용
- a0: `parse_lenient` — 본문 안 `hypotheses` 배열 완결 항목·첫 JSON 값·`"service"` 문자열 탐색 순으로
  가설 추출, 스키마 위반·코드 울타리·잘린 JSON 허용. 추출 실패 = 사용 불가 출력(실패 사유 `llm_output_unusable`)
"""

import json
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from incident_intelligence.investigation.domain.finding import ToolCall
from incident_intelligence.investigation.domain.json_schema import schema_errors

MAX_HYPOTHESES = 5
MAX_PLANNED_CALLS = 4
LENIENT_CONFIDENCE = 0.5
FENCE = re.compile(r"^```(?:json)?\s*(.*?)\s*```$", re.DOTALL)
HYPOTHESES_ARRAY = re.compile(r'"hypothes[ei]s"\s*:\s*\[', re.IGNORECASE)
SERVICE_FIELD = re.compile(r'"service"\s*:\s*"([^"]+)"')
MECHANISM_FIELD = re.compile(r'"mechanism"\s*:\s*"([^"]+)"')
CONFIDENCE_FIELD = re.compile(r'"confidence"\s*:\s*([01](?:\.\d+)?)')


def planner_output_schema(tools: Iterable[str]) -> dict[str, Any]:
    """도구 이름 enum = 권한 목록 (Tool Executor도 같은 목록으로 재검사)."""
    return {
        "type": "object",
        "required": ["hypotheses", "plan"],
        "properties": {
            "hypotheses": {
                "type": "array",
                "maxItems": MAX_HYPOTHESES,
                "items": {
                    "type": "object",
                    "required": ["service", "mechanism", "confidence", "evidence_ids"],
                    "properties": {
                        "service": {"type": "string", "minLength": 1, "maxLength": 100},
                        "mechanism": {"type": "string", "minLength": 1, "maxLength": 300},
                        "confidence": {"type": "number", "minimum": 0, "maximum": 1},
                        "evidence_ids": {"type": "array", "maxItems": 20, "items": {"type": "string"}},
                    },
                },
            },
            "plan": {
                "type": "array",
                "maxItems": MAX_PLANNED_CALLS,
                "items": {
                    "type": "object",
                    "required": ["tool", "args"],
                    "properties": {"tool": {"enum": sorted(tools)}, "args": {"type": "object"}},
                },
            },
        },
    }


@dataclass(frozen=True)
class Hypothesis:
    service: str
    mechanism: str
    confidence: float
    evidence_ids: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "service": self.service,
            "mechanism": self.mechanism,
            "confidence": self.confidence,
            "evidence_ids": list(self.evidence_ids),
        }


@dataclass(frozen=True)
class PlannerOutput:
    hypotheses: tuple[Hypothesis, ...]
    plan: tuple[ToolCall, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "hypotheses": [hypothesis.to_dict() for hypothesis in self.hypotheses],
            "plan": [call.to_dict() for call in self.plan],
        }


@dataclass(frozen=True)
class ParseResult:
    output: PlannerOutput | None
    errors: tuple[str, ...]


def _unfence(text: str) -> str:
    stripped = text.strip()
    match = FENCE.match(stripped)
    return match.group(1) if match else stripped


def _output(document: Mapping[str, Any]) -> PlannerOutput:
    hypotheses = tuple(
        Hypothesis(
            str(item["service"]).strip(),
            str(item["mechanism"]).strip(),
            float(item["confidence"]),
            tuple(str(ref).strip() for ref in item["evidence_ids"]),
        )
        for item in document["hypotheses"]
    )
    plan = tuple(ToolCall(str(item["tool"]), dict(item["args"])) for item in document["plan"])
    return PlannerOutput(hypotheses, plan)


def parse_strict(text: str, schema: Mapping[str, Any]) -> ParseResult:
    try:
        document = json.loads(_unfence(text))
    except json.JSONDecodeError as error:
        return ParseResult(None, (f"not valid JSON: {error.msg} at char {error.pos}",))
    errors = schema_errors(document, schema)
    if errors:
        return ParseResult(None, tuple(errors[:10]))
    return ParseResult(_output(document), ())


def _first_object(text: str) -> Any:
    """본문 안 첫 디코딩 가능 JSON 객체 (코드 울타리·앞뒤 설명문 무시, 잘린 바깥 객체면 안쪽 완결 객체)."""
    start = text.find("{")
    while start != -1:
        try:
            document, _ = json.JSONDecoder().raw_decode(text, start)
            return document
        except json.JSONDecodeError:
            start = text.find("{", start + 1)
    return None


def _array_items(text: str) -> list[Any]:
    """`"hypotheses": [` 뒤 완결 객체들 (배열·문서가 중간에 잘려도 완결된 항목은 채택)."""
    match = HYPOTHESES_ARRAY.search(text)
    if match is None:
        return []
    decoder = json.JSONDecoder()
    items: list[Any] = []
    position = match.end()
    while position < len(text):
        while position < len(text) and text[position] in " \t\r\n,":
            position += 1
        if position >= len(text) or text[position] != "{":
            break
        try:
            item, position = decoder.raw_decode(text, position)
        except json.JSONDecodeError:
            break
        items.append(item)
    return items


def _service_of(item: Mapping[str, Any], allow_plural: bool) -> str | None:
    service = item.get("service")
    if isinstance(service, str) and service.strip():
        return service.strip()
    services = item.get("services") if allow_plural else None
    if isinstance(services, list) and services and isinstance(services[0], str) and services[0].strip():
        return services[0].strip()
    return None


def _lenient_hypothesis(item: Any, allow_plural: bool = False) -> Hypothesis | None:
    """allow_plural: `services` 복수형은 `hypotheses` 배열 항목에서만 (근거 항목의 services = 가설 아님)."""
    if not isinstance(item, dict) or "evidence_id" in item:  # 근거 되풀이 항목 제외
        return None
    if (service := _service_of(item, allow_plural)) is None:
        return None
    confidence = item.get("confidence")
    if isinstance(confidence, bool) or not isinstance(confidence, int | float):
        confidence = LENIENT_CONFIDENCE
    refs = item.get("evidence_ids")
    return Hypothesis(
        service,
        str(item.get("mechanism") or "").strip() or "unspecified",
        float(confidence),
        tuple(str(ref) for ref in refs) if isinstance(refs, list) else (),
    )


def _nested_dicts(document: Any) -> list[dict[str, Any]]:
    """너비 우선 순서의 모든 객체 (`{"hypothesis": {...}}`·`[{...}]` 같은 감싼 형태)."""
    found: list[dict[str, Any]] = []
    queue = [document]
    while queue:
        value = queue.pop(0)
        if isinstance(value, dict):
            found.append(value)
            queue.extend(value.values())
        elif isinstance(value, list):
            queue.extend(value)
    return found


def _regex_hypothesis(text: str) -> Hypothesis | None:
    match = SERVICE_FIELD.search(text)
    if match is None:
        return None
    mechanism = MECHANISM_FIELD.search(text)
    confidence = CONFIDENCE_FIELD.search(text)
    value = float(confidence.group(1)) if confidence else LENIENT_CONFIDENCE
    return Hypothesis(
        match.group(1).strip(),
        mechanism.group(1).strip() if mechanism else "unspecified",
        value if 0 <= value <= 1 else LENIENT_CONFIDENCE,
    )


def parse_lenient(text: str) -> ParseResult:
    """a0 기준선: 스키마 위반·잘린 JSON에서도 가설 추출 시도. 계획은 무시(첫 응답 채택).

    우선순위: `hypotheses` 배열의 완결 항목(`service`, 없으면 `services` 첫 값) → 첫 JSON 값 안 `service` 객체 →
    문자열 탐색 `"service": "..."`. 근거 되풀이(`evidence_id` 항목·`services`)는 가설로 채택하지 않음.
    모두 실패 = 사용 불가 출력(규칙 기반 후보로 대체 안 함).
    """
    hypotheses = [
        h for item in _array_items(text) if (h := _lenient_hypothesis(item, allow_plural=True)) is not None
    ]
    if not hypotheses:
        objects = _nested_dicts(_first_object(text))
        hypotheses = [h for item in objects if (h := _lenient_hypothesis(item)) is not None][:1]
    if not hypotheses:
        found = _regex_hypothesis(text)
        hypotheses = [found] if found else []
    if not hypotheses:
        return ParseResult(None, ("no hypothesis found",))
    return ParseResult(PlannerOutput(tuple(hypotheses[:MAX_HYPOTHESES]), ()), ())
