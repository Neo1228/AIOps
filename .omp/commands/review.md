---
description: 현재 diff의 규칙 위반 검토 (rules-reviewer 에이전트)
argument-hint: "[검토 범위: 경로 또는 git 범위]"
---

1. `rules-reviewer` 에이전트 실행. 검토 범위: `$ARGUMENTS` (비어 있으면 `git diff HEAD`와 미추적 파일 전체)
2. 결과 표(심각도, 파일:줄, 규칙 ID, 발견 사항, 수정 제안) 그대로 제시
3. `blocker` 발견 시 커밋 보류, 수정 뒤 재검토
4. 검토 에이전트의 파일 수정 금지. 수정은 메인 세션 책임
