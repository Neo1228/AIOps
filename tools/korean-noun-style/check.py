#!/usr/bin/env python3
"""한국어 개조식 문체 검사: 끝말(E), 번역 투·군더더기(T), 맞춤법(M), 커밋 제목(C).

쓰임
  python3 check.py 문서.md [...]
  python3 check.py --allow 수신함,보관함 문서.md      # 허용 낱말 추가(저장소의 .kns-allow 파일도 자동으로 읽음)
  python3 check.py --endings warn 사용자-가이드.md     # 최종 사용자 문서: 끝말 규칙을 경고로
  git log -1 --format=%B | python3 check.py --commit -
  python3 check.py --list-rules

출력: <파일>:<줄>: <등급> <코드> <설명> | <걸린 부분>   (--format json 가능)
종료 코드: error가 하나라도 있으면 1
"""
import sys

from kns.cli import run_noun

if __name__ == "__main__":
    sys.exit(run_noun("check.py", __doc__, sys.argv[1:]))
