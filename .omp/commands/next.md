---
description: STATUS·ROADMAP 기준 다음 작업 하나 선택과 계획 수립
argument-hint: "[작업 ID]"
---

1. `docs/STATUS.md`, `docs/ROADMAP.md` 확인. 작업 관련 `docs/PROJECT.md` 절도 확인
2. 현재 Phase의 가장 앞선 미완료 작업 **하나** 선택. `$ARGUMENTS`로 작업 ID 지정 시 그 작업. 단, 현재 Phase 작업 한정 (R1)
3. 계획 제시
   - 작업 ID와 완료 조건 (ROADMAP 원문)
   - 먼저 정할 열린 질문과 기본안
   - 변경 파일 목록과 해당 `rule://` 규칙
   - 게이트 기술 필요 여부 (필요 시 구현 대신 `/adr` 초안)
   - API·이벤트 변경 시 `/contract` 선행, 상태 있는 도메인 추가 시 `domain-modeler` 에이전트 활용
   - 완료 증명 검증 방법 (`make check` + 작업별 증거)
4. 열린 질문이 실험 설계를 바꾸면 사용자 확인, 아니면 기본안으로 진행
5. 구현 뒤 `make check` 실행, `/review`(`rules-reviewer`) 검토, ROADMAP 체크박스와 STATUS 갱신
