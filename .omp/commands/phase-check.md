---
description: 현재 Phase 완료 조건의 증거 기반 점검 (phase-auditor 에이전트)
---

1. `phase-auditor` 에이전트에 현재 Phase 감사 위임. 추가 지시: $ARGUMENTS
2. 결과 표 확인

   | 조건(원문) | 판정 (충족 / 미충족 / 증거 없음) | 증거 | 부족한 것 |
   |---|---|---|---|

3. 증거는 파일 경로, run_id, 명령 출력처럼 확인 가능한 것만. "증거 없음"의 "충족" 표기 금지 (R3, R9)
4. `make check` 결과를 표 아래에 첨부
5. 모든 조건 충족 시에만 Phase 종료와 다음 Phase 작업 분해 제안. ROADMAP 반영은 사용자 동의 뒤
