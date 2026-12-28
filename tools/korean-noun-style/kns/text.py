"""검사에서 잡음(코드, 링크, URL, 인용)을 걷어내고 낱말을 자르는 순수 함수."""
import re

_NOISE = [
    (re.compile(r"(`+)(?:(?!\1).)+\1"), " CODE "),                      # 인라인 코드(백틱 여러 개 포함)
    (re.compile(r"!\[\[[^\]]*\]\]"), " "),                               # 위키 이미지
    (re.compile(r"!\[[^\]]*\]\([^)]*\)"), " "),                          # 이미지
    (re.compile(r"\[([^\]\s]*-[^\]\s]*)\]\([^)]*\)"), " LINK "),         # 파일 이름 같은 링크 라벨
    (re.compile(r"\]\([^)]*\)"), "]"),                                   # 링크 주소
    (re.compile(r"\"[^\"]*\"|“[^”]*”|‘[^’]*’|「[^」]*」|『[^』]*』|(?<![가-힣A-Za-z])'[^']+'"), " QUOTE "),
    (re.compile(r"https?://\S+"), " URL "),
    (re.compile(r"<[^>]+>"), " "),
]


# 공문서 날짜(`2026. 12. 28.`, `2026. 12. 28.(월)`, `12. 28.~29.`)와 끝 표시(`끝.`, `1부.`)의 마침표는 문장 끝이 아님
_DAY = r"(?:\s?\([월화수목금토일]\))?"
_YMD = rf"(?:\d{{4}}\.\s?\d{{1,2}}\.(?:\s?\d{{1,2}}\.)?|\d{{1,2}}\.\s?\d{{1,2}}\.){_DAY}"  # 2026. 12. 28. / 2026. 12. / 12. 28.
_OFFICIAL_DATE = re.compile(rf"(?<![\d.]){_YMD}(?:\s?~\s?(?:{_YMD}|\d{{1,2}}\.{_DAY}))?")
_DOC_END = re.compile(r"(\d+\s?[부매건권통장쪽]\.)?\s*끝\.\s*$|\d+\s?[부매건권통장쪽]\.\s*$")


def mask_official(line: str) -> str:
    """마침표가 문장 끝이 아닌 공문서 표기를 DATE, END로 바꾼다."""
    return _DOC_END.sub(" END", _OFFICIAL_DATE.sub("DATE", line))


def strip_noise(line: str) -> str:
    for rx, rep in _NOISE:
        line = rx.sub(rep, line)
    return mask_official(line)


_TRAIL = re.compile(r"[\s*_~:.,;!?\"'\]\[…→←↔·]+$")
_PAREN = re.compile(r"\s*\([^()]*\)\s*$")
_WORD = re.compile(r"([가-힣A-Za-z0-9]+)$")


def last_word(seg: str) -> str:
    s = seg.strip()
    for _ in range(3):
        s = _TRAIL.sub("", _PAREN.sub("", s))
    m = _WORD.search(s)
    return m.group(1) if m else ""


_DELIM_CELL = re.compile(r"\s*:?-{3,}:?\s*")
_SENT = re.compile(r"(?<=[가-힣A-Za-z0-9)\]])[.;]\s+")


def cells(line: str):
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|") and not s.endswith("\\|"):
        s = s[:-1]
    return re.split(r"(?<!\\)\|", s)


def segments(line: str, table: bool = False):
    """표 칸과 문장 경계로 나눈 조각."""
    for cell in (cells(line) if table or line.lstrip().startswith("|") else [line]):
        if _DELIM_CELL.fullmatch(cell):
            continue
        for part in _SENT.split(cell):
            if part.strip():
                yield part
