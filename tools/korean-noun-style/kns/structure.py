"""구조와 문장 길이(S) 검사. 모두 warn."""
import re

from .lexicon import STATE_NOUNS, VAGUE_HEAD, VAGUE_TAIL, noun_tail
from .markdown import BULLET_CHARS, iter_lines
from .report import Issue
from .text import cells, mask_official

DOTS = "·ㆍ･"
CUT_TAIL = {"적", "는", "은", "이", "가", "를", "을", "와", "과", "며", "고", "면", "서", "로", "위해", "때문에", "대한", "관한"}
# '~으로', '~에서'로 끝나는 생략형("이유는 문단으로")은 개조식에서 흔해 제외
CUT_SUFFIX = re.compile(r"(하며|되며|이며|으며|하고|되고|이고|해서|돼서|되어서|라서|이라|[가-힣][을를])$")
# 문장 종결로 보는 끝. '지'(페이지), '라'(인프라), '오'(시나리오)처럼 명사와 겹치는 한 글자 꼴은 넣지 않음
SENTENCE_END = ("다", "요", "죠", "니까", "니다", "시오", "하라", "으라", "하자", "까", "네", "줘", "해", "`")
VAGUE_ALWAYS = {"관련", "진행", "수행", "존재"}
NOUN_EUL = ("마을", "가을", "노을", "고을")  # '-을'로 끝나는 명사(S20 제외)
ARROW_START = re.compile(r"^(->|→|=>)\s")
CONNECTOR = re.compile(r"^(그리고|또한|따라서|즉|그러나|하지만)(?![가-힣])")
DOUBLE_PASSIVE = re.compile(r"(되어|보여|읽혀|쓰여|불려|나뉘어|바뀌어)([지-짛]|져|졌)")
TRANSLATIONESE = re.compile(r"에 의해|에 의한|에 있어서|함에 있어")
TRANSLATIONESE_SOFT = re.compile(r"에 대해서?|에 대한|[를을] 통해|[를을] 통한")
NOISE = re.compile(r"`[^`]*`|\[[^\]]*\]\([^)]*\)|https?://\S+")
THOUSANDS = re.compile(r"(?<=\d),(?=\d{3})")
SINGLE_TILDE = re.compile(r"(?<![~\\])~(?!~)")
SENT_END = re.compile(r"(?<=[.!?])\s+")
VERBAL_END = re.compile(r"(했|됐|았|었|였|하|되|좋|많|적)음$")
# 문장 끝 문체: 합쇼체(-습니다/-ㅂ니다/-십시오), 해요체(-요), 한다체(-다/-는가)
STYLE_END = [
    ("합쇼체", re.compile(r"(니다|니까|십시오|시오)[.!?]?$")),
    ("해요체", re.compile(r"[가-힣](?<![필중개수주소])요[.!?]?$")),  # 필요, 중요, 개요 같은 명사 제외
    ("한다체", re.compile(r"[가-힣]다[.!?]?$|는가[.?]?$")),
]


def _style(sentence):
    for name, rx in STYLE_END:
        if rx.search(sentence):
            return name
    return None


def _vague(words):
    last = words[-1]
    if last in STATE_NOUNS or noun_tail(last):
        return False
    if last in VAGUE_ALWAYS:
        return True
    if last in VAGUE_TAIL:  # 사항, 내용, 부분: '변경 내용' 같은 템플릿 라벨은 허용
        return len(words) == 1 or words[-2] in VAGUE_HEAD or words[-2] in VAGUE_ALWAYS
    return last.endswith(("슴", "됨", "임")) or (last.endswith("함") and len(last) > 2) or bool(VERBAL_END.search(last))


def _arrow_count(body):
    """메뉴 경로(`설정 → 네트워크 → 프록시`)처럼 짧은 명사만 이은 화살표는 세지 않음."""
    parts = re.split(r"\s*(?:→|->)\s*", body)
    if len(parts) > 1 and all(0 < len(p.strip()) <= 12 for p in parts):
        return 0
    return len(parts) - 1


def _commas(body):
    """천 단위 쉼표와, 공백 없는 낱말만 나열한 쉼표(`빨강, 주황, 노랑`)는 세지 않음."""
    s = THOUSANDS.sub("", body)
    parts = [p.strip() for p in s.split(",")]
    if len(parts) > 1 and all(p and " " not in p for p in parts[1:-1]):
        return 0
    return s.count(",")


def check_text(name, text, skip=frozenset()):
    warns = []

    def warn(no, code, msg):
        if code not in skip:
            warns.append(Issue(name, no, "warn", code, msg))

    bullets = conn = run = 0
    prev = None
    styles = []  # (줄, 문체): 설명 문단의 문장 끝
    for line in iter_lines(text):
        i, st = line.no, line.raw.strip()
        adjacent = prev is not None and prev.no == i - 1
        # 문단 줄 수(S7), 화살표 줄 렌더링(S21), 문장 중간 줄바꿈(S18)
        if line.kind == "prose":
            run = run + 1 if adjacent and prev.kind == "prose" else 1
        else:
            run = 0
        if run == 4:
            warn(i, "S7", "문단 4줄 이상")
        if ARROW_START.match(st) and adjacent and prev.kind != "table":
            warn(i, "S21", "화살표 줄이 앞 줄에 붙어 렌더링: `- → 결과` 하위 항목이나 같은 줄로")
        if (line.kind == "continuation" and adjacent and prev.kind == "item" and not ARROW_START.match(st)):
            a = prev.raw.rstrip()
            if a.endswith((",", "와", "과", "및", "의", "로", "서")) or (len(a) > 100 and not a.endswith((".", "?", "!"))):
                warn(i, "S18", "문장 중간 줄바꿈")
        prev = line

        if line.kind == "heading":
            if len(line.text) > 40:
                warn(i, "S15", "제목 40자 초과")
            continue
        st = mask_official(st)  # 공문서 날짜와 '끝.'의 마침표는 문장 끝이 아님
        body = NOISE.sub("", st)
        if line.kind == "table":
            cs = [c.strip() for c in cells(st)]
            if any(len(NOISE.sub("", c).strip()) > 60 for c in cs):
                warn(i, "S9", "표 셀 60자 초과")
            if any(c.endswith(".") and not re.fullmatch(r":?-{3,}:?", c) for c in cs):
                warn(i, "S5", "표 셀 끝 마침표")
            if sum(body.count(ch) for ch in DOTS) >= 2:
                warn(i, "S14", "가운뎃점 2개 이상")
            continue
        is_bullet = line.kind == "item" and st[0] in BULLET_CHARS
        if line.kind in ("prose", "continuation"):
            unquoted = re.sub(r"\"[^\"]*\"|“[^”]*”|‘[^’]*’|'[^']*'", "Q", mask_official(line.text))  # 인용문은 문체 판정 제외
            for s in SENT_END.split(re.sub(r"`[^`]*`", "X", unquoted)):
                sty = _style(s.strip().rstrip(")\"'”’"))
                if sty:
                    styles.append((i, sty))
        is_ordered = line.kind == "item" and not is_bullet
        if is_bullet:
            if line.depth == 1:
                bullets += 1
                conn += bool(CONNECTOR.match(line.text))
            if line.depth >= 3:
                warn(i, "S3", "불릿 3단계 이상: 표, 번호 목록, 별도 절로")
            if not re.match(r"^[-*+] \[[ xX]\]", st) and st.endswith("."):
                warn(i, "S5", "불릿 끝 마침표")
        elif is_ordered and st.endswith(".") and not st[:-1].rstrip().endswith(SENTENCE_END):
            warn(i, "S5", "번호 목록 끝 마침표")
        if len(body) > 160:
            warn(i, "S1", "줄 160자 초과")
        if sum(body.count(ch) for ch in DOTS) >= 2:
            warn(i, "S14", "가운뎃점 2개 이상")
        toks = body.split()
        lasttok = re.sub(r"[.!?]+$", "", toks[-1]) if toks else ""
        if lasttok in CUT_TAIL or (is_bullet and CUT_SUFFIX.search(lasttok) and not lasttok.endswith(NOUN_EUL)):
            warn(i, "S20", "문장 절단 의심: " + lasttok)
        if st.endswith(".") and line.kind != "item":
            words = st[:-1].split()
            if words and not words[-1].endswith(SENTENCE_END):
                warn(i, "S19", "불필요한 마침표")
        if DOUBLE_PASSIVE.search(body):
            warn(i, "S13", "이중 피동")
        if TRANSLATIONESE.search(body) or len(TRANSLATIONESE_SOFT.findall(body)) >= 2:
            warn(i, "S12", "번역 투 표현")
        words = re.sub(r"[.!?\s]+$", "", body).split()
        labeled = bool(re.match(r"^[-*+]?\s*[^:]{1,12}:\s", line.text + " ")) and ":" in line.text  # `직무: 교육 기획 및 진행`
        if words and not labeled and _vague(words):
            warn(i, "S16", "모호한 종결: " + words[-1])
        sentences = [s for s in SENT_END.split(re.sub(r"`[^`]*`", "X", body)) if s.strip()]
        if any(len(s.strip()) > 90 for s in sentences):
            warn(i, "S11", "문장 90자 초과")
        if len(sentences) >= 3 and sorted(len(s.strip()) for s in sentences)[len(sentences) // 2] < 25:
            warn(i, "S10", "짧은 문장 3개 연결")
        if _arrow_count(body) > 1:
            warn(i, "S8", "화살표 2회 이상")
        if is_bullet and len(re.findall(r"[.!?](?:\s|$)", body)) >= 2:
            warn(i, "S6", "불릿 안 문장 2개")
        if _commas(body) >= 4:
            warn(i, "S2", "쉼표 4개 이상")
        if len(SINGLE_TILDE.findall(body)) >= 2:
            warn(i, "S22", "물결표 2개: GFM 취소선 위험, `\\~`로 이스케이프하거나 한 줄에 범위 1개")
    if bullets >= 10 and conn / bullets > 0.2:
        warn(0, "S4", "접속사 시작 불릿 20% 초과")
    # 설명 문단 문체 혼용: 주된 문체와 다른 문장이 2개 이상이고 20% 이상이면 첫 문장 위치에 경고
    if len(styles) >= 5:
        counts = {}
        for _, s in styles:
            counts[s] = counts.get(s, 0) + 1
        main = max(counts, key=counts.get)
        minor = [(n, s) for n, s in styles if s != main]
        if len(minor) >= 2 and len(minor) / len(styles) >= 0.2:
            warn(minor[0][0], "S23", f"문단 문체 혼용: 주로 {main}, {minor[0][1]} {len(minor)}문장. 한 문서는 한 문체로")
    return sorted(warns, key=lambda w: (w.line, w.code))
