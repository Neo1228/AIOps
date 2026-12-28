# korean-noun-style 검사기(내장 사본)

한국어 문서의 명사 종결 개조식 검사. `make lint-docs`, `make pre-commit`에서 실행.

| 파일 | 내용 |
| --- | --- |
| `check.py` | 원본 검사기 진입점 사본. 수정 금지 |
| `kns/` | 검사기 엔진(Markdown 해석, 끝말·문구·구조 규칙, 출력). 수정 금지 |
| `allow.txt` | 저장소 전용 허용 목록(오탐 명사). 낱말마다 사유 주석 필수 |

## 원본

| 항목 | 값 |
| --- | --- |
| 원본 위치 | `~/.claude/skills/korean-noun-style/scripts/` |
| 원본 버전 | 3.2.0 |
| 규칙 설명 | 원본 스킬의 `SKILL.md`, `references/01-principles.md`, 규칙 목록은 `python3 tools/korean-noun-style/check.py --list-rules` |
| 사본 기준 SHA-256 | `5de031e4ec2751e8cd88aec244b261d1d86435224b2a8339142839a9748d30c6` |

## 원본 동기화

1. 원본 복사(`check.py` 한 파일만 복사하면 import 오류)

   ```sh
   src=~/.claude/skills/korean-noun-style/scripts
   cp "$src/check.py" tools/korean-noun-style/check.py
   rsync -a --delete --exclude=__pycache__ "$src/kns/" tools/korean-noun-style/kns/
   cat tools/korean-noun-style/check.py tools/korean-noun-style/kns/*.py | shasum -a 256
   ```

2. 위 표의 SHA-256과 원본 버전 갱신
3. `make lint-docs` 실행, 새 오류는 문서 수정 또는 `allow.txt` 추가로 처리
4. 검사 범위: 목록/표/제목/체크리스트. 설명 문단은 자연스러운 문장 허용

- 저장소 전용 예외는 `check.py`가 아니라 `allow.txt`에만 기록(동기화 때 유실 방지)
- 검사기 자체 개선은 원본 스킬에서 수정 후 이 절차로 반영
