"""끝말(E), 번역 투·군더더기(T), 맞춤법(M), 커밋 제목(C) 검사."""
import re

from .lexicon import (BOX_HAM, DA_NOUNS, GI_ALLOW, GI_TAIL, LEVEL_WORDS, NOUN_M_ALLOW, STATE_NOUNS, STATEMENT_ENDINGS, VERBAL_M,
                      VERBAL_M_WORD, noun_tail)
from .markdown import iter_lines
from .report import Issue
from .text import last_word, segments, strip_noise


def _syllables(final):
    """받침 인덱스가 final인 한글 음절 전체(정규식 문자 집합용)."""
    return "".join(chr(0xAC00 + i) for i in range(11172) if i % 28 == final)


def _any_final(ch):
    """받침만 다른 음절 범위: '지' → [지-짛]. 활용형(집니다, 합니다)까지 잡기 위함."""
    return f"[{ch}-{chr(ord(ch) + 27)}]"


RIEUL = _syllables(8)   # 할, 볼, 쓸 …: '할 수 있음'만 잡고 '변수 없음'은 거름
NIEUN = _syllables(4)   # 한, 된, 는 …
JI, HA = _any_final("지"), _any_final("하")
RIEUL_VERB = "".join(c for c in RIEUL if c not in "실철별술결발탈일설")  # 실수, 철수, 별수 같은 명사 제외

_PHRASES = [
    (r"에\s?의(해|한|하여|하면)", "T1", "'~에 의해': 행위자를 주어로(\"A에 의해 삭제\" → \"A가 삭제\", \"A로 삭제\")"),
    (r"[을를]\s?통(해|한|하여)", "T2", "'~를 통해': 수단은 '~로', 경로는 '~를 거쳐', 장소는 '~에서'"),
    (r"에\s?(대해|대한|대하여|관해|관한|관하여)", "T3", "'~에 대한/관한': 꾸밈 관계로 줄이기(\"보안에 대한 검토\" → \"보안 검토\")"),
    (rf"(되어|보여|쓰여|닫혀|끊겨|불려|읽혀|놓여|짜여|나뉘어|바뀌어|쌓여|열려|걸려)({JI}|져|졌)", "T4",
     "이중 피동: '되어지다' → '되다', '보여지다' → '보이다'"),
    (rf"[{RIEUL}]\s수\s?(있|없)", "T5", "'~할 수 있다': 가능이 요점이 아니면 빼기(\"확인할 수 있음\" → \"확인 가능\" 또는 \"확인\")"),
    (rf"[{NIEUN}던]\s것이\s?(필요|중요|좋|바람직|가능|핵심)|[{NIEUN}]\s것이다", "T6",
     "'~하는 것': 명사로 바로(\"재시작하는 것이 필요\" → \"재시작 필요\")"),
    (r"[을를]\s?(가지(고(?![^.,]{0,15}?(?:오|와|가시|가서|가면|가세요|가십시오|갈|간다|계|다니))|며|는|다)|가진|가졌|가집"
     r"|가져(?![가-갛오-옿와-왛]))", "T7", "'~를 가지다'(have) 직역: '~가 있다', 동작 명사는 '하다'(\"회의를 가졌다\" → \"회의했다\")"),
    (r"의\s?경우", "T8", "'~의 경우': '~은/는' 또는 '~이면'"),
    (r"에\s?있어서|함에\s?있어", "T9", "'~에 있어서': '~에서', '~할 때'"),
    (r"(?<![일날때])(으로|로)부터", "T10", "'~로부터': '~에서', '~에게서'"),
    (r"[을를]\s?진행", "T11", "'~를 진행': 동작 명사 그대로(\"시험을 진행\" → \"시험\")"),
    (r"(개선|감소|증가|발생|변화|향상|완료|종료|정지|연결|분리)시(키|켜|켰|킨|킬|킴)", "T12", "'-시키다' 남용: '-하다' 또는 명사 그대로"),
    (rf"하도록\s?({HA}|해(?!마다)|했)", "T13", "'~하도록 하다': '~하다'"),
    (rf"필요로\s?({HA}|해|했)|요구되|요구돼|불구하고|에\s?위치({HA}|해|했)", "T14", "번역·행정 투: '필요', '~지만', '~에 있다'"),
    (r"[가-힣]{2,}적인\s[가-힣]", "T15", "'-적인' 군더더기: 빼도 뜻이 같으면 빼기(\"기술적인 문제\" → \"기술 문제\")"),
    (r"(다양한|효과적으로|성공적으로|원활(한|하게|히)|획기적|혁신적|완벽(한|하게|히)|매우(?!\s?(?:만족|불만|그렇|아니|높|낮))|굉장히|상당히|훨씬 더)", "T16",
     "군더더기 수식어: 수치나 사실로 바꾸거나 빼기(\"성공적으로 배포\" → \"배포, 오류 0건\")"),
    (r"가장\s[^.,;]{1,30}?\s(중|가운데)\s?하나", "T17", "'가장 ~ 중 하나'(one of the most) 직역: '손꼽히는 ~' 또는 사실로"),
    (r"(우리들|저희들|여러분들|(?:각각의|모든)\s\S{2,}들(?=[을를이가은는에의과와도만\s.,]|$))", "T18", "'~들' 겹침: 복수가 이미 드러나면 '들' 빼기(\"모든 파일들\" → \"모든 파일\")"),
]
_B = r"(?<![가-힣])"
# 범용 문서용: 쉬운 말(국립국어원 공공언어 바로 쓰기, 행정 용어 순화), 차별 표현, 사물 높임. 모두 warn
_PHRASES += [
    (_B + r"(금일|익일|익월|익년|명일|금번|금회)(?=$|[^가-힣]|부터|까지|의|은|는|에|중)", "T20",
     "어려운 한자어: 금일→오늘, 익일→다음 날, 금번→이번, 명일→내일"),
    (_B + r"상기(?=\s(?:의|내용|사항|기간|금액|표|건|일시|장소)|\s?(?:와|과)\s?같)", "T20", "어려운 한자어: 상기→위(에 적은)"),
    (r"(?<![을를]\s)(?<![가-힣])당해(?=\s?(?:연도|년도|사업|회계|기관|업체))", "T20", "어려운 한자어: 당해→그, 해당"),
    (_B + r"(?:득(?:하|한|해|했)|필히|지득|거양|게첨|게첩|임석|패용|징구|성료|불출(?![마석]))", "T20",
     "어려운 한자어: 득하다→받다, 필히→반드시, 게첨→게시, 패용→달기, 징구→걷기"),
    (_B + r"(?:제반(?=\s)|수순|금명간|시건\s?장치|수범\s?사례|적의\s?조치)", "T20",
     "어려운 한자어: 제반→여러, 수순→순서, 금명간→곧, 시건장치→잠금장치"),
    (r"감안(?=하|해|한|할|했|됨)", "T20", "어려운 한자어: 감안하여→고려하여"),
    (_B + r"(?:소요(?=되|됩|돼|됐)|송부(?=하|해|한|합|드|했)|망년회|견습(?=생|\s?기간|사원)|구좌)", "T20",
     "어려운 한자어·일본어 투: 소요되다→걸리다·들다, 송부→보냄, 망년회→송년회, 견습→수습, 구좌→계좌"),
    (r"[을를]\s?요(?:함|한다|합니다)(?![가-힣])", "T20", "행정 투: '~을 요함' → '~하시기 바랍니다', '필요'"),
    (r"(?:철저|만전)[을를]\s?기(?:하|해|한|함|할)", "T20", "행정 투: '철저를 기하다' → '철저히 하다'"),
    (r"에\s?다름\s?아니", "T20", "일본어 투: '~에 다름 아니다' → '~와 다름없다', '~이다'"),
    (r"벙어리\s?장갑|(?<!의사\s)(?<!의사)(?:결정|선택)\s?장애(?!\s?(?:요인|발생|원인|복구|대응|시|가\s발생|로\s인한))|장애우|장애를?\s?앓"
     r"|꿀\s?먹은\s?벙어리|장님\s?코끼리|귀머거리|절름발이|눈먼\s?돈", "T21",
     "차별 표현: 벙어리장갑→손모아장갑, 결정 장애→결정하기 어려움, 장애우→장애인, 장애를 앓다→장애가 있다"),
    (r"처녀(?:작|출전|비행|항해|출판)|학부형|미망인(?!회)|여류\s?(?:작가|시인|화가)", "T21",
     "차별 표현: 처녀작→첫 작품, 학부형→학부모, 미망인→(고인의) 부인, 여류 작가→작가"),
    (r"(?:커피|음료|제품|상품|가격|금액|사이즈|재고|품절|결제)(?:[이가은는])?\s?(?:나오셨|이십니다|이세요|있으십|없으십|되십니다)"
     r"|(?:말씀|질문)이?\s?계(?:시|셔|셨)|원이세요|원이십니다|[이저그]쪽이세요"
     r"|(?:환불|포장|교환|결제|배송)(?:은|는|이|가)?\s?(?:다\s|안\s)?되(?:세요|셨|십니다)",
     "T22", "사물 높임: '커피 나오셨습니다' → '나왔습니다', '3만 원이세요' → '3만 원입니다', '말씀이 계시겠습니다' → '있겠습니다'"),
    (r"(?:님|장)\s?귀하(?![가-힣])", "T23", "서식 예절: 직함·님 뒤 '귀하' 중복('김 팀장님 귀하' → '김 팀장님께')"),
    (r"[가-힣]{2,4}\s(?:사원|주임|대리|과장|차장|부장|팀장|실장|매니저)\s?(?:드림|올림)", "T23",
     "서식 예절: 자기 직함은 이름 앞('홍길동 과장 드림' → '과장 홍길동 드림')"),
]
# 공문서(--profile official)에서만: 행정업무운영 편람 날짜·시각 표기
OFFICIAL = [
    (re.compile(r"(?<![\d.\-A-Za-z제])(?:(?:19|20)\d\d[.\-/]\s?0?\d{1,2}[.\-/]\s?0?\d{1,2}(?![\d])(?![.\-호])"
                r"|(?:19|20)\d\d\.\s?0\d\.|(?:19|20)\d\d\.\d{1,2}\.\d{1,2}\.?)"), "M3",
     "공문 날짜: '2026. 12. 28.'(연월일 뒤 마침표, 앞자리 0 없음, 마침표 뒤 한 칸)"),
    (re.compile(r"(?:오전|오후)\s?\d{1,2}\s?시"), "M3", "공문 시각: 24시각제 쌍점('오후 3시 20분' → '15:20')"),
]
PHRASES = [(re.compile(p), c, m) for p, c, m in _PHRASES]
DENSE = {"T2", "T3", "T15"}  # 사람 글에도 흔한 표현. 한 줄 2회 이상일 때만 경고

SPACING = [
    # '실수 없이', '철수 없이', '별수 없이'처럼 '-ㄹ수'가 명사인 경우 제외
    (re.compile(rf"([{RIEUL_VERB}])(?:수\s?|\s수)(있|없)"), lambda m: f"{m.group(1)} 수 {m.group(2)}", "의존 명사 '수'는 띄움"),
    (re.compile(r"(발생|실패|배포|장애|오류|요청|변경|완료|종료|호출|사용|적용|접속|실행|재시작|확인|초과|미만|도달|만료"
                r"|로그인|초기화|생성|삭제|수정|조회|필요|설치|업데이트|업그레이드|전환|이관|점검)시(?![가-힣])"),
     lambda m: f"{m.group(1)} 시", "'~할 때'의 '시'는 띄움(비상시, 평상시, 동시는 한 단어)"),
    (re.compile(r"(서비스|모듈|노드|팀|클러스터|시스템|파드|리전|컨테이너|프로세스|스레드|계정|부서)간(?![가-힣])"),
     lambda m: f"{m.group(1)} 간", "'사이'의 '간'은 띄움"),
    (re.compile(r"(?<![가-힣])안(돼|됩|되고|되면)"), lambda m: f"안 {m.group(1)}", "부정 부사 '안'은 띄움"),
    (re.compile(r"(?<![가-힣])(약|대략)\s?([\d,.]+\s?(?:[만억천백]\s?)?(?:명|개|건|곳|원|회|일|년|시간|분|가지)?)\s?(여|가량|쯤|정도)(?![가-힣])"),
     lambda m: f"{m.group(1)} {m.group(2).strip()} 또는 {m.group(2).strip()}{m.group(3)}", "겹말: '약'과 '-여', '-가량'은 하나만"),
    (re.compile(r"(?<![\d,.A-Za-z])(\d{5,})\s?(원|만\s?원|억\s?원)"), lambda m: f"{int(m.group(1)):,}{m.group(2)}", "금액은 세 자리마다 쉼표"),
]
# 언제나 틀리는 꼴(error)과, 외래어 표기법과 다르지만 관용이 있는 꼴(warn)
SPELLING = {"몇일": "며칠", "됬": "됐", "되서": "돼서", "되요": "돼요", "역활": "역할", "할께": "할게", "할껄": "할걸",
            "금새": "금세", "않돼": "안 돼", "않되요": "안 돼요", "염두해": "염두에", "어떻해": "어떡해", "어떡게": "어떻게",
            "어떻케": "어떻게"}
LOANWORD = {"캐쉬": "캐시", "메세지": "메시지", "어플리케이션": "애플리케이션", "컨텐츠": "콘텐츠", "디렉토리": "디렉터리",
            "리더쉽": "리더십", "워크샵": "워크숍", "메뉴얼": "매뉴얼", "마켓팅": "마케팅", "패널티": "페널티", "싸인펜": "사인펜",
            "악세사리": "액세서리", "플랜카드": "플래카드", "네비게이션": "내비게이션", "컨퍼런스": "콘퍼런스",
            "프리젠테이션": "프레젠테이션"}
SPELL_RX = re.compile("|".join(sorted(map(re.escape, {**SPELLING, **LOANWORD}), key=len, reverse=True)))
YUL = re.compile(r"(?<![가-힣])([가-힣]*)([가-힣])(율|률)(?![가-힣])")  # 맞춤법 제11항

REQUEST_TAIL = ("바람", "요망")
PLAIN_PRESENT = re.compile(rf"[{NIEUN}]다$")  # 한다, 된다, 바꾼다, 읽는다

TITLE_PARTICLE = re.compile(r"(?<=[가-힣])(을|를|은|는|에서|에게|으로|의)$")
CONV_TITLE = re.compile(r"^(\[[^\]]+\]\s*)?([a-z]+)(\([^)]+\))?!?:\s+(.+?)(\s+\([A-Z]+-\d+\))?$")
TRAILER = re.compile(r"^[A-Za-z-]+:\s")
SLUG = re.compile(r"[0-9A-Za-z가-힣_.]+(-[0-9A-Za-z가-힣_.]+)+")

ITEM_KINDS = ("heading", "table", "item")


E2_MSG = "명사형 어미(-함/-됨/-음/-임) 종결. 동작 명사로 끝맺기(\"삭제함\" → \"삭제\", \"검증됨\" → \"검증 완료\")"
E2M_MSG = "명사형 어미(-ㅁ) 종결. 동작 명사로 끝맺기(\"버그 고침\" → \"버그 수정\", \"기간 늘림\" → \"기간 연장\")"
VERBAL_STATE = re.compile(r"(?:[고어아여해]|되어|돼)\s?(?:있음|없음)$")  # '진행되고 있음', '설치되어 있음'은 서술
# '강한 바람', '부는 바람'처럼 꾸밈을 받는 '바람'은 명사. '확인 바람'의 '인'은 명사 끝이라 넣지 않음
ADNOMINAL_END = {"한", "는", "던", "운", "된", "찬", "센", "쁜", "른", "큰", "온", "진", "의"}


def ending_issue(word, allow=frozenset(), seg="", table_cell=False):
    """목록·표·제목 끝말 판정. 반환: (code, msg) 또는 None. T19는 warn."""
    if not word or not re.search(r"[가-힣]$", word):
        return None
    seg = seg.rstrip(" .)")
    words = seg.split()
    prev = words[-2] if len(words) >= 2 else ""
    if word in allow or any(word.endswith(a) and len(a) >= 2 for a in allow):
        return None
    if table_cell and len(words) == 1 and word in LEVEL_WORDS:  # 표 칸의 등급 값
        return None
    if word in STATE_NOUNS:
        return ("E2", E2_MSG) if VERBAL_STATE.search(seg) else None
    if word.endswith(("수있음", "수없음")):  # 띄어쓰기 오류는 M1로
        return None
    if word == "것" and re.search(r"(?:할|될|않을|말)\s?것$", seg):
        return ("T19", "지시 투 끝말(-할 것): 위압감('확인할 것' → '확인 필요', '확인해 주시기 바랍니다')")
    if word == "요망" or (word == "바람" and prev and prev[-1] not in ADNOMINAL_END):
        return ("T19", "요청 투 끝말(-바람/-요망): 권위적으로 읽힘(\"검토 바람\" → \"검토 요청\", \"확인해 주세요\")")
    if not word.endswith(DA_NOUNS) and (word.endswith(STATEMENT_ENDINGS) or _predicate_da(word)):
        return ("E1", "서술형 종결(-다/-요). 명사로 끝맺기(\"확인했다\" → \"확인\", \"실패한다\" → \"실패\")")
    if word in ("함", "됨") and prev:  # '동결하기로 함', '처리 완료 됨'
        return ("E2", E2_MSG)
    if word[-1] in "함됨음임슴" and len(word) >= 2 and not noun_tail(word):
        return ("E2", E2_MSG)
    if word.endswith(BOX_HAM) and re.search(r"[을를]$", prev):  # '쓰레기를 수거함'
        return ("E2", E2_MSG)
    if seg.endswith(NOUN_M_ALLOW):
        return None
    if word.endswith(VERBAL_M) or (word in VERBAL_M_WORD and prev):
        return ("E2", E2M_MSG)
    if word.endswith(GI_TAIL) and not word.endswith(GI_ALLOW) and (word.endswith(("하기", "되기")) or _clause_gi(seg)):
        return ("E3", "'-기' 종결. 명사로 끝맺기(\"확인하기\" → \"확인\")")
    return None


def _clause_gi(seg):
    """'-기'가 동작 서술인지. 라벨(`영역 2: 깨우기`)과 메뉴 이름(`찾기`)은 빼고, 목적어가 있거나 3어절 이상이면 서술."""
    tail = seg.rsplit(":", 1)[-1].split()
    return len(tail) >= 3 or any(re.search(r"[가-힣][을를]$", w) for w in tail[:-1])


def _predicate_da(word):
    """'-다'로 끝나는 서술어인지. 받침 없는 명사 뒤 서술격 조사('먼저다', '문제다')까지 서술어라,
    '-다'로 끝나는 명사(DA_NOUNS)만 빼고 모두 서술어로 본다."""
    return len(word) >= 2 and word.endswith("다") and not word.endswith(DA_NOUNS)  # 'CPU다'도 서술어


def phrase_issues(body):
    """반환: [(code, msg, snippet)]. 번역 투, 군더더기, 맞춤법."""
    hits = [(c, msg, m) for rx, c, msg in PHRASES for m in rx.finditer(body)]
    dense = sum(1 for c, _, _ in hits if c in DENSE)
    out = [(c, msg, body[max(0, m.start() - 12):m.end() + 6].strip()) for c, msg, m in hits if c not in DENSE or dense >= 2]
    for rx, fix, why in SPACING:
        out += [("M1", f"띄어쓰기: {why}(\"{m.group(0)}\" → \"{fix(m)}\")", m.group(0)) for m in rx.finditer(body)]
    for m in SPELL_RX.finditer(body):
        w = m.group(0)
        if w in SPELLING:
            out.append(("M1!", f"맞춤법: \"{w}\" → \"{SPELLING[w]}\"", body[max(0, m.start() - 6):m.end() + 4].strip()))
        else:
            out.append(("M1", f"외래어 표기: \"{w}\" → \"{LOANWORD[w]}\"(팀 관용 표기가 있으면 그것을 따름)",
                        body[max(0, m.start() - 6):m.end() + 4].strip()))
    for m in YUL.finditer(body):
        j = (ord(m.group(2)) - 0xAC00) % 28
        if (j in (0, 4)) != (m.group(3) == "율"):
            right = m.group(1) + m.group(2) + ("율" if j in (0, 4) else "률")
            out.append(("M2", f"맞춤법: 모음·ㄴ 받침 뒤는 '율', 그 밖은 '률'(\"{m.group(0)}\" → \"{right}\")",
                        body[max(0, m.start() - 6):m.end() + 4].strip()))
    return out


def title_issues(name, st, conventional):
    """커밋·PR 제목. 반환: (issues, 끝말 검사할 요약문)."""
    issues = []
    m = CONV_TITLE.match(st)
    if m:
        subj = m.group(4)
    else:
        if conventional:
            issues.append(Issue(name, 1, "error", "C1", "제목 형식: <type>(<scope>): <변경 내용>", st))
        subj = re.sub(r"^\[[^\]]+\]\s*", "", st)
    if len(subj) > 50:
        issues.append(Issue(name, 1, "warn", "C2", "제목 요약 50자 초과: 핵심만 남기고 세부는 본문으로(길이 상한은 저장소 설정 우선)", subj))
    if subj.endswith("."):
        issues.append(Issue(name, 1, "error", "C3", "제목 끝 마침표", subj))
    for w in subj.split():
        if TITLE_PARTICLE.search(w) and len(w) > 2:
            issues.append(Issue(name, 1, "warn", "C4", "제목 조사: 빼도 뜻이 같으면 빼기", w))
    return issues, subj


POLITE_ENDINGS = ("세요", "십시오", "시오", "바랍니다", "드립니다")  # 요청·절차 문장만. '추진합니다' 같은 서술은 제외


def check_text(name, text, allow=frozenset(), commit=False, conventional=False, endings="error", official=False,
               polite_ok=False):
    """endings: error(기본) | warn | off. official: 공문서 표기 검사(M3).
    polite_ok: 목록의 정중한 요청·절차 문장(-세요, -십시오, -습니다)을 끝말 검사에서 제외(guide, official)"""
    issues = []
    for line in iter_lines(text):
        i, st = line.no, line.raw.strip()
        if commit and (st.startswith("#") or (i > 1 and TRAILER.match(st))):
            continue
        body = strip_noise(line.text)
        is_item = line.kind in ITEM_KINDS
        title = commit and i == 1
        if title:
            t_issues, body = title_issues(name, st, conventional)
            issues += t_issues
            is_item = True
        if is_item and endings != "off":
            for seg in segments(body, table=line.kind == "table"):
                if SLUG.fullmatch(seg.strip()):  # 파일 이름, 식별자
                    continue
                w = last_word(seg)
                iss = ending_issue(w, allow, seg, table_cell=line.kind == "table")
                if not iss:
                    continue
                if polite_ok and iss[0] == "E1" and w.endswith(POLITE_ENDINGS):  # 안내문·설명서의 요청·절차 문장
                    continue
                if polite_ok and line.kind == "heading" and iss[0] == "E3":  # 설명서의 '시작하기' 같은 제목은 허용
                    continue
                if title and iss[0] == "E1" and PLAIN_PRESENT.search(w):
                    issues.append(Issue(name, i, "warn", "C5", "제목 평서형: 저장소 관례가 아니면 명사 종결(\"수정한다\" → \"수정\")", w))
                else:
                    level = "warn" if iss[0] == "T19" else endings
                    issues.append(Issue(name, i, level, iss[0], iss[1], seg.strip()[-40:]))
        for c, msg, snip in phrase_issues(body):
            if c.startswith("M") and any(a in snip for a in allow):  # 사람 이름 같은 허용 낱말(예: 박상률)
                continue
            level = "error" if c.endswith("!") else "warn"
            issues.append(Issue(name, i, level, c.rstrip("!"), msg, snip))
        if official:
            src = strip_noise_keep_dates(line.text)
            for rx, c, msg in OFFICIAL:
                issues += [Issue(name, i, "warn", c, msg, m.group(0)) for m in rx.finditer(src)]
    return issues


def strip_noise_keep_dates(text):
    """공문 표기 검사용: 코드와 URL만 지우고 날짜는 남김."""
    return re.sub(r"`[^`]*`|https?://\S+", " ", text)
