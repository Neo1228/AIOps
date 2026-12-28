"""규칙 목록의 단일 출처. 문서 표와 --list-rules 출력이 여기서 나온다.

코드는 저장소 게이트가 파싱하므로 바꾸거나 재사용하지 않는다(S17은 결번).
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class Rule:
    code: str
    level: str   # error | warn
    tool: str    # noun(check.py) | structure(check_structure.py)
    scope: str   # 목록·표·제목 | 전체 | 커밋 제목
    summary: str


RULES = [
    Rule("E1", "error", "noun", "목록·표·제목", "서술형 끝말(-다, -요, -습니다)"),
    Rule("E2", "error", "noun", "목록·표·제목", "명사형 어미 끝말(-함, -됨, -음, -임, -슴, 고침류). 없음, 있음, 수신함 같은 명사는 허용"),
    Rule("E3", "error", "noun", "목록·표·제목", "'-기' 끝말"),
    Rule("T1", "warn", "noun", "전체", "'~에 의해'"),
    Rule("T2", "warn", "noun", "전체", "'~를 통해'(한 줄 2회 이상일 때만)"),
    Rule("T3", "warn", "noun", "전체", "'~에 대한/관한'(한 줄 2회 이상일 때만)"),
    Rule("T4", "warn", "noun", "전체", "이중 피동"),
    Rule("T5", "warn", "noun", "전체", "'~할 수 있다'"),
    Rule("T6", "warn", "noun", "전체", "'~하는 것이 필요/중요', '~하는 것이다'"),
    Rule("T7", "warn", "noun", "전체", "'~를 가지다'(have) 직역"),
    Rule("T8", "warn", "noun", "전체", "'~의 경우'"),
    Rule("T9", "warn", "noun", "전체", "'~에 있어서'"),
    Rule("T10", "warn", "noun", "전체", "'~로부터'"),
    Rule("T11", "warn", "noun", "전체", "'~를 진행'"),
    Rule("T12", "warn", "noun", "전체", "'-시키다' 남용"),
    Rule("T13", "warn", "noun", "전체", "'~하도록 하다'"),
    Rule("T14", "warn", "noun", "전체", "번역·행정 투('필요로 하다', '불구하고', '~에 위치하다')"),
    Rule("T15", "warn", "noun", "전체", "'-적인'(한 줄 2회 이상일 때만)"),
    Rule("T16", "warn", "noun", "전체", "군더더기 수식어('다양한', '성공적으로', '매우')"),
    Rule("T17", "warn", "noun", "전체", "'가장 ~ 중 하나'"),
    Rule("T18", "warn", "noun", "전체", "'~들' 겹침('모든 파일들')"),
    Rule("T19", "warn", "noun", "목록·표·제목", "요청·지시 투 끝말(-바람, -요망, -할 것)"),
    Rule("T20", "warn", "noun", "전체", "어려운 한자어·행정 투·일본어 투(금일, 상기, 감안, ~을 요함, ~에 다름 아니다)"),
    Rule("T21", "warn", "noun", "전체", "차별·편견 표현(결정 장애, 장애우, 학부형, 처녀작)"),
    Rule("T22", "warn", "noun", "전체", "사물 높임('커피 나오셨습니다', '말씀이 계시겠습니다')"),
    Rule("T23", "warn", "noun", "전체", "서식 예절(직함 뒤 '귀하' 중복, '홍길동 과장 드림')"),
    Rule("M1", "warn", "noun", "전체", "띄어쓰기('할수', '발생시', '서비스간'), 외래어 표기, 겹말('약 30여'), 금액 쉼표. 확실한 맞춤법 오류(됬, 몇일)는 error"),
    Rule("M2", "warn", "noun", "전체", "'율/률' 구분"),
    Rule("M3", "warn", "noun", "공문서", "편람 날짜·시각 표기(--profile official일 때만)"),
    Rule("C1", "error", "noun", "커밋 제목", "Conventional Commits 형식(--conventional일 때만)"),
    Rule("C2", "warn", "noun", "커밋 제목", "요약 50자 초과(상한은 저장소 설정 우선)"),
    Rule("C3", "error", "noun", "커밋 제목", "끝 마침표"),
    Rule("C4", "warn", "noun", "커밋 제목", "뺄 수 있는 조사"),
    Rule("C5", "warn", "noun", "커밋 제목", "평서 현재형('~한다'), 저장소 관례면 무시"),
    Rule("S1", "warn", "structure", "전체", "줄 160자 초과"),
    Rule("S2", "warn", "structure", "전체", "쉼표 4개 이상(천 단위 쉼표 제외)"),
    Rule("S3", "warn", "structure", "목록", "불릿 3단계 이상"),
    Rule("S4", "warn", "structure", "문서", "접속사로 시작하는 불릿 20% 초과"),
    Rule("S5", "warn", "structure", "목록·표", "항목이나 표 셀 끝 마침표"),
    Rule("S6", "warn", "structure", "목록", "한 항목에 문장 2개 이상"),
    Rule("S7", "warn", "structure", "문단", "문단 4줄 이상"),
    Rule("S8", "warn", "structure", "전체", "화살표 2회 이상"),
    Rule("S9", "warn", "structure", "표", "표 셀 60자 초과"),
    Rule("S10", "warn", "structure", "전체", "짧은 문장 3개 이상 연결"),
    Rule("S11", "warn", "structure", "전체", "문장 90자 초과"),
    Rule("S12", "warn", "structure", "전체", "번역 투('~에 의해', '~에 있어서', 밀집한 '~에 대한/~를 통해')"),
    Rule("S13", "warn", "structure", "전체", "이중 피동"),
    Rule("S14", "warn", "structure", "전체", "가운뎃점 2개 이상(스타일 제한)"),
    Rule("S15", "warn", "structure", "제목", "제목 40자 초과"),
    Rule("S16", "warn", "structure", "전체", "모호한 끝말('사항', '관련', '-됨')"),
    Rule("S18", "warn", "structure", "목록", "문장 중간 줄바꿈"),
    Rule("S19", "warn", "structure", "전체", "명사로 끝난 줄의 마침표"),
    Rule("S20", "warn", "structure", "전체", "잘린 문장('~가', '~하며')"),
    Rule("S21", "warn", "structure", "전체", "줄 맨 앞 화살표가 앞 줄에 붙어 렌더링"),
    Rule("S22", "warn", "structure", "전체", "한 줄 물결표 2개(GFM 취소선 위험)"),
    Rule("S23", "warn", "structure", "문서", "설명 문단의 문체 혼용(합쇼체, 해요체, 한다체)"),
]
BY_CODE = {r.code: r for r in RULES}


def table(tool=None) -> str:
    rows = [r for r in RULES if tool in (None, r.tool)]
    out = ["| 코드 | 등급 | 범위 | 내용 |", "|---|---|---|---|"]
    out += [f"| {r.code} | {r.level} | {r.scope} | {r.summary} |" for r in rows]
    return "\n".join(out)
