"""selection의 오류 코드 분류와 계약(`contracts/http/common.yaml`) 대조.

ErrorCode의 category 구분(`# POLICY_REJECTION`, `# SYSTEM_FAILURE`)과 HTTP 상태는 YAML 주석이라
YAML 파서 결과에 미포함. 계약 파일 줄을 직접 해석.
"""

import re
from pathlib import Path

import pytest

from incident_intelligence.ingestion.domain.event import ErrorCategory
from incident_intelligence.ingestion.domain.selection import (
    POLICY_REJECTION_CODES,
    SYSTEM_FAILURE_CODES,
    category_of,
)

COMMON_CONTRACT = Path(__file__).resolve().parents[2] / "contracts" / "http" / "common.yaml"
SCHEMA_HEADER = re.compile(r"^    (?P<name>\w+):\s*$")
INLINE_ENUM = re.compile(r"^\s+enum:\s*\[(?P<values>[^\]]*)\]")
SECTION_COMMENT = re.compile(r"^\s+#\s*(?P<category>[A-Z_]+)\s*$")
ENUM_ITEM = re.compile(r"^\s+-\s+(?P<code>[A-Z][A-Z0-9_]+)\s*(?:#\s*(?P<status>\d{3}))?")


def schema_lines(name: str) -> list[str]:
    lines = COMMON_CONTRACT.read_text(encoding="utf-8").splitlines()
    start = next(
        index for index, line in enumerate(lines) if SCHEMA_HEADER.match(line) and f" {name}:" in line
    )
    block = []
    for line in lines[start + 1 :]:
        if SCHEMA_HEADER.match(line) or (line.strip() and not line.startswith("      ")):
            break
        block.append(line)
    return block


def contract_error_categories() -> set[str]:
    for line in schema_lines("ErrorCategory"):
        if match := INLINE_ENUM.match(line):
            return {value.strip() for value in match["values"].split(",")}
    raise AssertionError("ErrorCategory enum 부재")


def contract_error_codes() -> list[tuple[str, str, int]]:
    """(code, 주석 category, 주석 HTTP 상태) 목록."""
    codes = []
    category = None
    for line in schema_lines("ErrorCode"):
        if section := SECTION_COMMENT.match(line):
            category = section["category"]
        elif (item := ENUM_ITEM.match(line)) and item["status"]:
            assert category is not None, f"category 주석 없는 코드: {item['code']}"
            codes.append((item["code"], category, int(item["status"])))
    return codes


def test_error_category_values_match_contract():
    assert {category.value for category in ErrorCategory} == contract_error_categories()


def test_code_lists_match_contract_sections():
    codes = contract_error_codes()
    assert codes, "ErrorCode enum 해석 실패"
    by_section = {
        category: {code for code, section, _ in codes if section == category}
        for category in contract_error_categories()
    }
    assert by_section[ErrorCategory.POLICY_REJECTION.value] == POLICY_REJECTION_CODES
    assert by_section[ErrorCategory.SYSTEM_FAILURE.value] == SYSTEM_FAILURE_CODES


@pytest.mark.parametrize(("code", "section", "status"), contract_error_codes())
def test_category_of_code_agrees_with_contract_status_when_status_absent(code, section, status):
    assert category_of(code, None) == ErrorCategory(section) == category_of(None, status)
