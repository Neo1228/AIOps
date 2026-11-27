# korean-noun-style 검사기(내장 사본)

한국어 문서의 명사 종결 개조식 검사. `make lint-docs`, `make pre-commit`에서 실행.

| 파일 | 내용 |
| --- | --- |
| `check.py` | 원본 검사기 사본. 수정 금지 |
| `allow.txt` | 저장소 전용 허용 목록(오탐 명사). 낱말마다 사유 주석 필수 |

## 원본

| 항목 | 값 |
| --- | --- |
| 원본 위치 | `~/.claude/skills/korean-noun-style/scripts/check.py` |
| 규칙 설명 | 원본 스킬의 `SKILL.md`, `references/rules.md` |
| 사본 기준 SHA-256 | `d9c6175b831d17dc617f6c5b3b37283b71dbd1132d717fee8d89713056bb7918` |

## 원본 동기화

1. 원본 복사

   ```sh
   cp ~/.claude/skills/korean-noun-style/scripts/check.py tools/korean-noun-style/check.py
   shasum -a 256 tools/korean-noun-style/check.py
   ```

2. 위 표의 SHA-256 갱신
3. `make lint-docs` 실행, 새 오류는 문서 수정 또는 `allow.txt` 추가로 처리

- 저장소 전용 예외는 `check.py`가 아니라 `allow.txt`에만 기록(동기화 때 유실 방지)
- 검사기 자체 개선은 원본 스킬에서 수정 후 이 절차로 반영
