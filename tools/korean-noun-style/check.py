#!/usr/bin/env python3
"""한국어 개조식·명사 종결 문체 검사기.

쓰임
  python3 check.py 문서.md [문서2.md ...]      # 문서 검사
  python3 check.py --commit -                 # 커밋 메시지(표준 입력) 검사. 첫 줄은 제목 규칙까지
  git log -1 --format=%B | python3 check.py --commit -
  python3 check.py --allow 프레임,스트림 문서.md  # 명사 허용 목록 추가

출력: <파일>:<줄>: <등급> <규칙> <설명> | <걸린 부분>
  error = 규칙 위반(종결 어미). warn = 사람이 판단할 후보(번역 투, 군더더기)
종료 코드: error가 하나라도 있으면 1

판정 원리
  - 코드 블록, 인라인 코드, 인용("..."·'...'), URL, 링크 주소, HTML 주석, 머리말(front matter)은 건너뜀
  - 나쁜 예를 일부러 적은 구간은 <!-- style-check: off --> ~ <!-- style-check: on --> 로 감쌈
  - 줄을 표 칸(|)과 문장 경계(". ", "; ", 줄 끝)로 나눈 뒤 마지막 낱말의 끝 음절을 봄
  - 끝 음절 받침이 ㅁ·ㄻ이면 명사형 어미(-ㅁ/-음) 후보. 사전 명사(시험, 이름 등)는 허용 목록으로 거름
  - "-다/-요/-니다" 끝은 서술형 종결
"""
import re
import sys

# 받침 ㅁ·ㄻ으로 끝나도 원래 명사인 말(사전 등재 명사, 외래어)
NOUN_ALLOW = set("""
시험 실험 점검 경험 위험 보험 처음 다음 마음 소음 잡음 녹음 발음 이름 사람 그림 느낌 기쁨 슬픔 움직임 죽음 삶 꿈 잠 힘 몸 밤
점 검 감 금 참 틈 흠 뜸 범 품 섬 침 담 탐 팀 폼 줌 룸 램 컬럼 칼럼 쿼럼
흐름 모음 묶음 걸음 물음 믿음 모임 얼음 웃음 울음 싸움 아픔 가르침 마침 기침 무게 배움 춤 앎 셈 쉼 꾸밈 맺음 이음 줄임 되풀이 볼일 일꾼 짐작 마감 시험판
시스템 플랫폼 프로그램 다이어그램 스트림 볼륨 알람 프레임 타임 네임 게임 체크섬 스킴 스키마 아이템 랜덤 커스텀 프리미엄 드림
업스트림 다운스트림 데이터스트림 메인스트림 워크스트림 옵티멈 미니멈 맥시멈 서브시스템 파일시스템 에코시스템 텔레메트리
대시보드 볼륨 키바나 리듬 알고리즘 메커니즘 패러다임 프로그래밍 스트리밍 비트스트림 클러스터 클레임 블룸 줌인
설계도 구성도 상태 기준 매니페스트 장담 일람 검토 모범 정범 공범 강점 약점 단점 장점 시점 지점 시작점 종점 관점 문제점
힘 암
""".split())
# 받침 ㅁ 명사 가운데 낱말 끝 일부로 자주 오는 것(예: "기록 시점", "약점")
NOUN_SUFFIX_ALLOW = ("점", "시험", "실험", "점검", "경험", "위험", "보험", "시스템", "스트림", "플랫폼", "프로그램", "다이어그램",
                     "알고리즘", "메커니즘", "체크섬", "볼륨", "알람", "프레임", "이름", "그림", "사람", "다음", "처음", "마음",
                     # 받침 ㅁ으로 끝나는 한자어 명사(미포함, 무책임처럼 접두사가 붙어도 명사)
                     "포함", "결함", "책임", "운임", "신임", "후임", "전임", "위임", "겸임", "열람", "회람", "관심", "중심", "핵심",
                     "결심", "안심", "조심", "의심", "부담", "상담", "농담", "개념", "관념", "기념", "공감", "실감", "예감", "요금",
                     "자금", "임금", "세금", "현금", "오염", "감염", "기점", "논점", "쟁점", "초점", "요점", "거점", "만점", "감점",
                     "시점", "지점", "단점", "장점", "약점", "강점", "점검", "실험", "경험", "시험", "보험", "위험", "흐름", "물음")

DA_NOUNS = {"바다", "판다", "소다", "보다", "마다", "아이다", "카다", "람다", "코다", "오메가다"}
STATEMENT_ENDINGS = ("습니다", "니다", "어요", "아요", "해요", "에요", "예요", "이다", "한다", "된다", "있다", "없다", "했다", "였다", "었다", "았다", "졌다", "진다", "같다", "많다", "적다", "크다", "작다", "높다", "낮다")

PHRASES = [
    # (정규식, 규칙, 설명) — 모두 warn
    (r"에\s?의(해|한|하여|하면)", "T1", "'~에 의해': 행위자를 주어로(\"A에 의해 삭제\" → \"A가 삭제\", \"A로 삭제\")"),
    (r"[을를]\s?통(해|한|하여)", "T2", "'~를 통해': 수단은 '~로', 경로는 '~를 거쳐', 장소는 '~에서'"),
    (r"에\s?(대해|대한|대하여|관해|관한|관하여)", "T3", "'~에 대한/관한': 꾸밈 관계로 줄이기(\"보안에 대한 검토\" → \"보안 검토\")"),
    (r"(되어|보여|쓰여|닫혀|잊혀|끊겨|불려|읽혀|놓여|짜여|나뉘어|바뀌어|쌓여|열려|걸려)지", "T4", "이중 피동: '되어지다' → '되다', '보여지다' → '보이다'"),
    (r"[ㄹ을]?\s?수\s?(있|없)", "T5", "'~할 수 있다': 가능이 요점이 아니면 빼기(\"확인할 수 있음\" → \"확인 가능\" 또는 그냥 \"확인\")"),
    (r"(는|은|ㄴ|던)\s?것(이|은|을|으로|임|이다)", "T6", "'~하는 것': 명사로 바로(\"재시작하는 것이 필요\" → \"재시작 필요\")"),
    (r"가지(고|다|는|며)|가진다|가졌", "T7", "'~를 가지다'(have) 직역: '~가 있다', 동작 명사는 '하다'"),
    (r"의\s?경우", "T8", "'~의 경우': '~은/는' 또는 '~이면'"),
    (r"에\s?있어(서)?", "T9", "'~에 있어서': '~에서', '~할 때'"),
    (r"(으로|로)부터", "T10", "'~로부터': '~에서', '~에게서'"),
    (r"[을를]\s?진행", "T11", "'~를 진행': 동작 명사 그대로(\"시험을 진행\" → \"시험\")"),
    (r"(개선|감소|증가|발생|변화|향상|완료|종료|정지|연결|분리)시키", "T12", "'-시키다' 남용: '-하다' 또는 명사 그대로"),
    (r"하도록\s?하", "T13", "'~하도록 하다': '~하다'"),
    (r"필요로\s?하|요구되|불구하고|에\s?위치", "T14", "번역·행정 투: '필요', '~지만', '~에 있다'"),
    (r"\S+적\s(인|으로)", "T15", "'-적' 군더더기: 빼도 뜻이 같으면 빼기(\"기술적 문제\" → \"기술 문제\")"),

]
PHRASES = [(re.compile(p), c, m) for p, c, m in PHRASES]

TITLE_PARTICLE = re.compile(r"(?<=[가-힣])(을|를|이|가|은|는|에서|에게|으로|에|의)$")
CONV_TITLE = re.compile(r"^(\[[^\]]+\]\s*)?(feat|fix|refactor|test|docs|build|ci|chore|perf|release)(\([^)]+\))?:\s+(.+?)(\s+\([A-Z]+-\d+\))?$")

SLUG = re.compile(r"[0-9A-Za-z가-힣_.]+(-[0-9A-Za-z가-힣_.]+)+")
HANGUL_BASE = 0xAC00


def jong(ch):
    """한글 음절의 받침 인덱스(없으면 0). 한글이 아니면 -1."""
    o = ord(ch) - HANGUL_BASE
    if 0 <= o < 11172:
        return o % 28
    return -1


JONG_M = {16, 10}  # ㅁ, ㄻ


def strip_noise(line):
    line = re.sub(r"`[^`]*`", " CODE ", line)
    line = re.sub(r"!\[\[[^\]]*\]\]", " ", line)
    line = re.sub(r"\[([^\]\s]*-[^\]\s]*)\]\([^)]*\)", " LINK ", line)  # 파일 이름 링크
    line = re.sub(r"\]\([^)]*\)", "]", line)
    line = re.sub(r"\"[^\"]*\"|“[^”]*”|‘[^’]*’|(?<![가-힣A-Za-z])'[^']+'", " QUOTE ", line)  # 인용(로그 문구, 화면 문구)은 원문 유지
    line = re.sub(r"https?://\S+", " URL ", line)
    line = re.sub(r"<!--.*?-->", " ", line)
    line = re.sub(r"<[^>]+>", " ", line)
    return line


def last_word(seg):
    s = seg.strip()
    # 끝의 괄호 보충, 강조, 문장 부호 걷어 냄
    for _ in range(3):
        s = re.sub(r"\s*\([^()]*\)\s*$", "", s)
        s = re.sub(r"[\s*_~:.,;!?\"'\]\[…→←↔·]+$", "", s)
    m = re.search(r"([가-힣A-Za-z0-9]+)$", s)
    return m.group(1) if m else ""


def ending_issue(word, extra_allow):
    if not word or not re.search(r"[가-힣]$", word):
        return None
    if word in NOUN_ALLOW or word in extra_allow:
        return None
    if word.endswith(STATEMENT_ENDINGS) or (word.endswith("다") and len(word) >= 2 and word not in DA_NOUNS):
        return ("E1", "서술형 종결(-다/-요). 명사로 끝맺기(\"확인했다\" → \"확인\")")
    if word.endswith(('함', '됨', '음', '임', '슴')) and len(word) >= 2:
        if word.endswith(NOUN_SUFFIX_ALLOW) or any(word.endswith(a) and len(a) >= 2 for a in extra_allow):
            return None
        return ("E2", "명사형 어미(-ㅁ/-음/-함/-임) 종결. 한자어·명사로 끝맺기(\"멈춤\" → \"정지\", \"없음\" → \"0건\"/\"미해당\")")
    if word.endswith(("하기", "되기", "남기기", "보내기", "올리기", "늘리기", "줄이기", "막기", "두기")):
        return ("E3", "'-기' 종결. 명사로 끝맺기(\"확인하기\" → \"확인\")")
    return None


def segments(line):
    cells = [c for c in line.split("|")] if line.lstrip().startswith("|") else [line]
    for c in cells:
        if re.fullmatch(r"\s*:?-{3,}:?\s*", c):
            continue
        for part in re.split(r"(?<=[가-힣A-Za-z0-9)\]])[.;]\s+", c):
            if part.strip():
                yield part


def check_text(name, text, extra_allow, commit=False, profile="standard"):
    issues = []
    lines = text.splitlines()
    in_code = False
    skip = False
    in_front = bool(lines) and lines[0].strip() == "---"
    for i, raw in enumerate(lines, 1):
        st = raw.strip()
        if in_front:
            if i > 1 and st == "---":
                in_front = False
            continue
        if st.startswith("```") or st.startswith("~~~"):
            in_code = not in_code
            continue
        if st.startswith("<!-- style-check: off"):
            skip = True
            continue
        if st.startswith("<!-- style-check: on"):
            skip = False
            continue
        if skip or in_code or not st or st.startswith(("<!--", "#!")):
            continue
        if commit and st.startswith("#"):
            continue
        line = strip_noise(raw)
        body = re.sub(r"^\s*(#{1,6}\s|[-*+]\s+(\[[ xX]\]\s+)?|\d+[.)]\s+|>\s*)", "", line)
        is_item = True
        if commit and i == 1:
            m = CONV_TITLE.match(st)
            if not m:
                issues.append((name, i, "error", "C1", "제목 형식: <type>(<서비스>): <변경 내용> (<이슈 키>)", st))
            else:
                subj = m.group(4)
                if len(subj) > 50:
                    issues.append((name, i, "warn", "C2", "제목이 50자 넘음", subj))
                if subj.endswith("."):
                    issues.append((name, i, "error", "C3", "제목 끝 마침표", subj))
                for w in subj.split():
                    if TITLE_PARTICLE.search(w) and w not in NOUN_ALLOW and len(w) > 2:
                        issues.append((name, i, "warn", "C4", "제목 조사: 빼도 뜻이 같으면 빼기", w))
                body = subj
        for seg in segments(body):
            if SLUG.fullmatch(seg.strip()):  # 파일 이름·식별자(예: 03-1차-S3-끊김)
                continue
            w = last_word(seg)
            iss = ending_issue(w, extra_allow) if is_item else None
            if iss:
                level = "warn" if profile == "light" and iss[0] in ("E2", "E3") else "error"
                issues.append((name, i, level, iss[0], iss[1], seg.strip()[-40:]))
        for rx, code, msg in PHRASES:
            for m in rx.finditer(body):
                issues.append((name, i, "warn", code, msg, body[max(0, m.start() - 12):m.end() + 6].strip()))
    return issues


def main(argv):
    commit = False
    extra = set()
    profile = "standard"
    files = []
    it = iter(argv)
    for a in it:
        if a == "--commit":
            commit = True
        elif a == "--allow":
            extra |= set(next(it).split(","))
        elif a == "--profile":
            profile = next(it)
            if profile not in ("light", "standard"):
                print("--profile: light 또는 standard", file=sys.stderr)
                return 2
        elif a in ("-h", "--help"):
            print(__doc__)
            return 0
        else:
            files.append(a)
    if not files:
        files = ["-"]
    all_issues = []
    for f in files:
        text = sys.stdin.read() if f == "-" else open(f, encoding="utf-8").read()
        all_issues += check_text("<stdin>" if f == "-" else f, text, extra, commit, profile)
    for name, ln, lvl, code, msg, snip in all_issues:
        print(f"{name}:{ln}: {lvl} {code} {msg} | {snip}")
    e = sum(1 for x in all_issues if x[2] == "error")
    w = len(all_issues) - e
    print(f"-- error {e}, warn {w}", file=sys.stderr)
    return 1 if e else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
