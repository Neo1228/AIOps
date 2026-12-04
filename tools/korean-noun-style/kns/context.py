"""문서를 줄 단위 문맥으로 나눈다.

front matter, 코드 펜스, style-check off 구간은 검사 대상에서 제외한다.
나머지는 제목, 표, 목록 항목, 설명 문단으로 구분한다.
"""

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Line:
    no: int
    raw: str
    text: str
    kind: str


ITEM = re.compile(r"^\s*(?:[-*+]\s|\d+[.)]\s|>\s)")
HEADING = re.compile(r"^\s*#{1,6}\s")


def body(raw: str) -> str:
    line = re.sub(r"^\s*(#{1,6}\s|[-*+]\s+(\[[ xX]\]\s+)?|\d+[.)]\s+|>\s*)", "", raw)
    return line.strip()


def iter_lines(text: str):
    lines = text.splitlines()
    front = bool(lines) and lines[0].strip() == "---"
    fence = False
    skip = False
    for no, raw in enumerate(lines, 1):
        st = raw.strip()
        if front:
            if no > 1 and st == "---":
                front = False
            continue
        if st.startswith(("```", "~~~")):
            fence = not fence
            continue
        if fence:
            continue
        if st.startswith("<!-- style-check: off"):
            skip = True
            continue
        if st.startswith("<!-- style-check: on"):
            skip = False
            continue
        if skip or not st or st.startswith(("<!--", "#!")):
            continue
        if HEADING.match(raw):
            kind = "heading"
        elif st.startswith("|") and st.endswith("|"):
            kind = "table"
        elif ITEM.match(raw):
            kind = "item"
        else:
            kind = "prose"
        yield Line(no, raw, body(raw), kind)
