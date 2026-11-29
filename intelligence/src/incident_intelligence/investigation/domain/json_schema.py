"""JSON Schema(2020-12) 부분 검증기: LLM 출력·도구 인자 검증용 (PROJECT.md §15 Schema Validation).

새 의존성 0건 근거: 사용 키워드가 type·enum·required·properties·additionalProperties·items·minItems·maxItems·
minimum·maximum·minLength·maxLength뿐 → 표준 라이브러리로 충분 (jsonschema 패키지 미도입).
지원 밖 키워드는 무시하지 않고 오류 (스키마 작성 실수 조기 발견).
"""

from collections.abc import Mapping
from typing import Any

JSON_TYPES: Mapping[str, type | tuple[type, ...]] = {
    "object": dict,
    "array": list,
    "string": str,
    "number": (int, float),
    "integer": int,
    "boolean": bool,
    "null": type(None),
}
SUPPORTED_KEYWORDS = frozenset(
    {
        "$schema",
        "title",
        "description",
        "type",
        "enum",
        "required",
        "properties",
        "additionalProperties",
        "items",
        "minItems",
        "maxItems",
        "minimum",
        "maximum",
        "minLength",
        "maxLength",
    }
)


class UnsupportedSchemaError(ValueError):
    pass


def _type_matches(value: Any, name: str) -> bool:
    if isinstance(value, bool) and name in ("number", "integer"):
        return False
    return isinstance(value, JSON_TYPES[name])


def schema_errors(value: Any, schema: Mapping[str, Any], path: str = "$") -> list[str]:
    """위반 목록 (빈 목록 = 통과). 경로는 `$.hypotheses[0].service` 형식."""
    unsupported = set(schema) - SUPPORTED_KEYWORDS
    if unsupported:
        raise UnsupportedSchemaError(f"지원 밖 키워드 {sorted(unsupported)}")
    types = schema.get("type")
    if types is not None:
        names = [types] if isinstance(types, str) else list(types)
        if not any(_type_matches(value, name) for name in names):
            return [f"{path}: expected {'|'.join(names)}, got {type(value).__name__}"]
    errors: list[str] = []
    if "enum" in schema and value not in schema["enum"]:
        errors.append(f"{path}: {value!r} not one of {list(schema['enum'])}")
    if isinstance(value, int | float) and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            errors.append(f"{path}: {value!r} < minimum {schema['minimum']}")
        if "maximum" in schema and value > schema["maximum"]:
            errors.append(f"{path}: {value!r} > maximum {schema['maximum']}")
    if isinstance(value, str):
        if "minLength" in schema and len(value) < schema["minLength"]:
            errors.append(f"{path}: shorter than {schema['minLength']}")
        if "maxLength" in schema and len(value) > schema["maxLength"]:
            errors.append(f"{path}: longer than {schema['maxLength']}")
    if isinstance(value, list):
        if "minItems" in schema and len(value) < schema["minItems"]:
            errors.append(f"{path}: fewer than {schema['minItems']} items")
        if "maxItems" in schema and len(value) > schema["maxItems"]:
            errors.append(f"{path}: more than {schema['maxItems']} items")
        if "items" in schema:
            for index, item in enumerate(value):
                errors += schema_errors(item, schema["items"], f"{path}[{index}]")
    if isinstance(value, dict):
        errors += [f"{path}: missing {name}" for name in schema.get("required", []) if name not in value]
        properties = schema.get("properties", {})
        for name, item in value.items():
            if name in properties:
                errors += schema_errors(item, properties[name], f"{path}.{name}")
            elif schema.get("additionalProperties") is False:
                errors.append(f"{path}: unexpected {name}")
    return errors
