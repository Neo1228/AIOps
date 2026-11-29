"""Planner 출력: 원인 가설과 조사 계획 (LLM 출력, JSON Schema 검증).

- safe: `parse_strict` — JSON 1개(앞뒤 공백·코드 울타리만 허용) + 스키마 통과만 채택. 위반 사유는 재요청 문구에 사용
- a0: `parse_lenient` — 본문 안 첫 JSON 객체(실패 시 `"service": "..."` 문자열 탐색)에서 가설 추출, 스키마 위반 무시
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
SERVICE_FIELD = re.compile(r'"service"\s*:\s*"([^"]+)"')
MECHANISM_FIELD = re.compile(r'"mechanism"\s*:\s*"([^"]+)"')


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
    start = text.find("{")
    while start != -1:
        try:
            document, _ = json.JSONDecoder().raw_decode(text, start)
            return document
        except json.JSONDecodeError:
            start = text.find("{", start + 1)
    return None


def _lenient_hypothesis(item: Any) -> Hypothesis | None:
    if not isinstance(item, dict) or not isinstance(item.get("service"), str) or not item["service"].strip():
        return None
    confidence = item.get("confidence")
    if isinstance(confidence, bool) or not isinstance(confidence, int | float):
        confidence = LENIENT_CONFIDENCE
    refs = item.get("evidence_ids")
    return Hypothesis(
        item["service"].strip(),
        str(item.get("mechanism") or "").strip() or "unspecified",
        float(confidence),
        tuple(str(ref) for ref in refs) if isinstance(refs, list) else (),
    )


def parse_lenient(text: str) -> ParseResult:
    """a0 기준선: 스키마 위반·잘린 JSON에서도 가설 추출 시도. 계획은 무시(첫 응답 채택)."""
    document = _first_object(text)
    hypotheses: list[Hypothesis] = []
    if isinstance(document, dict):
        items = document.get("hypotheses")
        candidates = items if isinstance(items, list) else [document]
        hypotheses = [h for item in candidates if (h := _lenient_hypothesis(item)) is not None]
    if not hypotheses:
        services = SERVICE_FIELD.findall(text)
        mechanisms = MECHANISM_FIELD.findall(text)
        if services:
            hypotheses = [
                Hypothesis(services[0], mechanisms[0] if mechanisms else "unspecified", LENIENT_CONFIDENCE)
            ]
    if not hypotheses:
        return ParseResult(None, ("no hypothesis found",))
    return ParseResult(PlannerOutput(tuple(hypotheses), ()), ())
