"""Markdown 문서를 검사 단위(줄)로 나눈다.

검사에서 빼는 것: front matter, 코드 펜스(``` ~~~, 목록 안 펜스 포함), 들여쓴 코드 블록,
HTML 주석(줄 중간, 여러 줄 포함), 태그만 있는 HTML 줄, `<!-- style-check: off -->` ~ `<!-- style-check: on -->` 구간.
남는 줄은 heading, table, item, quote, continuation(목록 항목의 이어지는 줄), prose로 분류한다.
"""
from dataclasses import dataclass
import re

BACKTICK_FENCE = re.compile(r"^(`{3,})([^`]*)$")   # 정보 문자열에 백틱이 있으면 인라인 코드
TILDE_FENCE = re.compile(r"^(~{3,})(.*)$")
HEADING = re.compile(r"^ {0,3}#{1,6}(\s|$)")
# 목록 기호: Markdown(- * + 1.)과 한국 업무 문서 기호(□ ○ · ① 가. 1) (1) 등, 행정업무운영 편람 항목 기호 포함)
_HANGUL_ORDER = "가나다라마바사아자차카타파하"
BULLET_CHARS = "-*+•▪◦●○■□◆◇▶▷►‣∙·ㆍ◎❍◯▲△✓✔ㅇ"
_BULLETS = "[" + re.escape(BULLET_CHARS) + "]"
# 뒤에 공백 없이 붙여 써도 목록으로 보는 기호(`□추진 배경`, `①신청`)
_TIGHT = "□■○●◦◎❍◯▲△▶▷►①-⑳㉮-㉻㉠-㉭"
# `2026. 12. 28.`처럼 날짜로 시작하는 줄은 번호 목록이 아님
_ORDERED = (rf"\d{{1,9}}[.)](?!\s?\d{{1,2}}\.)|\(\d{{1,3}}\)|[{_HANGUL_ORDER}][.)]|\([{_HANGUL_ORDER}]\)|[①-⑳㉮-㉻㉠-㉭]")
ITEM = re.compile(rf"^(\s*)(?:(?:{_BULLETS}|{_ORDERED})(?:\s+|$)|[{_TIGHT}](?=[가-힣A-Za-z0-9]))")
NOTE = re.compile(r"^\s*※")
QUOTE = re.compile(r"^\s*>\s?")
TABLE_DELIM = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*$")
HTML_TAG_LINE = re.compile(r"^\s*</?[A-Za-z][^>]*>\s*$")
INLINE_COMMENT = re.compile(r"<!--.*?-->")
MARKER = re.compile(rf"^\s*(#{{1,6}}\s+|[-*+]\s+(\[[ xX]\]\s+)?|(?:{_BULLETS}|{_ORDERED})\s+|[{_TIGHT}](?=[가-힣A-Za-z0-9])|>\s?|※\s*)")


@dataclass(frozen=True)
class Line:
    no: int     # 1부터 시작하는 줄 번호
    raw: str    # 원문 줄(줄 안 HTML 주석은 뺌)
    text: str   # 목록 기호, 제목 기호, 인용 기호를 뗀 본문
    kind: str   # heading, table, item, quote, continuation, prose
    depth: int  # 목록 깊이(1부터, 목록 밖은 0)


def _indent(raw: str) -> int:
    n = 0
    for ch in raw:
        if ch == " ":
            n += 1
        elif ch == "\t":
            n += 4
        else:
            break
    return n


def body(raw: str) -> str:
    return MARKER.sub("", raw, count=1).strip()


def _cells(row: str) -> int:
    s = row.strip().strip("|")
    return len(re.split(r"(?<!\\)\|", s))


def _table_rows(lines):
    """표에 속한 줄 번호(0부터) 집합. GFM 기준: 파이프가 있는 머리글 + 같은 칸 수의 구분 행 + 이어지는 행."""
    rows = set()
    for i, raw in enumerate(lines):
        if i == 0 or "|" not in raw or not TABLE_DELIM.match(raw):
            continue
        head = lines[i - 1]
        if "|" not in head or _cells(head) != _cells(raw):
            continue
        rows.update((i - 1, i))
        j = i + 1
        while j < len(lines) and lines[j].strip() and "|" in lines[j]:
            rows.add(j)
            j += 1
    # 구분 행 없이 잘린 표 조각(`| a | b |`)도 표로 본다
    rows.update(i for i, raw in enumerate(lines) if len(raw.strip()) > 1 and raw.strip()[0] == raw.strip()[-1] == "|")
    return rows


def _fence_open(content):
    """펜스 시작이면 (문자, 길이)."""
    m = BACKTICK_FENCE.match(content) or TILDE_FENCE.match(content)
    return (m.group(1)[0], len(m.group(1))) if m else None


def iter_lines(text: str):
    lines = text.lstrip("\ufeff").splitlines()
    tables = _table_rows(lines)
    front = bool(lines) and lines[0].strip() == "---"
    fence = None        # (문자, 길이)
    comment = skip = False
    stack = []          # 열린 목록 항목의 본문 들여쓰기
    prev_blank = True
    prev_code = False   # 바로 앞 줄이 들여쓴 코드 블록인지(빈 줄은 이 상태를 유지)
    for idx, raw in enumerate(lines):
        no, st = idx + 1, raw.strip()
        if front:
            if idx > 0 and st in ("---", "..."):
                front = False
            continue
        if fence:
            s = raw.strip()
            if s and s[0] == fence[0] and len(s) - len(s.lstrip(fence[0])) >= fence[1] and not s.lstrip(fence[0]).strip():
                fence = None
            continue
        # HTML 주석: style-check 표지, 여러 줄 주석, 줄 안 주석
        if comment:
            if "-->" in raw:
                comment = False  # 주석이 닫히는 줄은 HTML 블록의 끝이라 줄 전체 제외
            continue
        if st.startswith("<!-- style-check: off"):
            skip = True
            continue
        if st.startswith("<!-- style-check: on"):
            skip = False
            continue
        if st.startswith("<!--"):  # 줄 머리 주석은 HTML 블록: 같은 줄 나머지도 제외
            comment = "-->" not in st
            continue
        if "<!--" in raw:  # 줄 중간 주석만 지움
            raw = INLINE_COMMENT.sub("", raw)
            if "<!--" in raw:
                raw, comment = raw[:raw.index("<!--")], True
            if not raw.strip():
                continue
        st = raw.strip()
        blank = not st
        if blank:
            prev_blank = True
            continue
        if skip or st.startswith("#!") or HTML_TAG_LINE.match(raw):
            prev_blank = False
            continue
        ind = _indent(raw)
        base = stack[-1] if stack else 0
        im = ITEM.match(raw)
        # 코드 펜스: 목록 기호 뒤나 목록 본문 들여쓰기 안에서도 열림
        if im:
            content = raw[im.end():].strip()
        else:
            content = st if ind <= base + 3 else ""  # 더 깊은 들여쓰기는 들여쓴 코드 블록의 내용
        f = _fence_open(content) if content else None
        if f:
            if im:
                while stack and ind < stack[-1]:
                    stack.pop()
                stack.append(im.end())
            fence, prev_blank, prev_code = f, False, False
            continue
        # 들여쓴 코드 블록: 목록 밖은 4칸, 목록 안은 본문 들여쓰기 + 4칸
        if ind >= base + 4 and (prev_blank or prev_code) and idx not in tables:
            prev_code, prev_blank = True, False
            continue
        prev_code = False
        qm = QUOTE.match(raw)
        inner = raw[qm.end():] if qm else ""
        if idx in tables:
            kind, text_ = "table", body(raw)
        elif HEADING.match(raw):
            kind, stack, text_ = "heading", [], body(raw)
        elif im:
            while stack and ind < stack[-1]:
                stack.pop()
            stack.append(im.end())  # 목록 본문이 시작하는 칸
            kind, text_ = "item", body(raw)
        elif qm and ITEM.match(inner):  # 인용 안의 목록은 목록으로 검사
            kind, text_ = "item", body(inner)
        elif qm or NOTE.match(raw):  # 인용과 ※ 참고는 설명 문단처럼 취급
            kind, text_ = "quote", body(raw)
        elif stack and (ind > 0 or not prev_blank):
            while stack and ind < stack[-1] and prev_blank:
                stack.pop()
            kind, text_ = ("continuation" if stack else "prose"), body(raw)
        else:
            kind, stack, text_ = "prose", [], body(raw)
        prev_blank = False
        depth = len(stack) if kind == "item" and im else (1 if kind == "item" else 0)
        yield Line(no, raw, text_, kind, depth)
