# evaluation — 분석 Agent 접근 금지 영역

시나리오 정의, 장애 주입 조건, 정답 데이터 보관 위치 (PROJECT.md §13.1, AGENTS.md R4).

| 위치 | 내용 | git |
| --- | --- | --- |
| `scenarios/` | 시나리오 정의: 주입 메커니즘, 파라미터, 단계별 시간, 기대 근본 원인 | 포함 |
| `ground-truth/<run_id>.json` | 실행별 정답: 시나리오, 주입 시각, 파라미터, 근본 원인, 실행기 로그 | 제외 |

## 접근 규칙

| 주체 | 읽기 | 쓰기 |
| --- | --- | --- |
| 실험 실행기 (`experiments/runner/`) | 허용 | 허용 |
| 평가기 (Phase 1부터) | 허용 | 결과만 |
| Incident Intelligence (`intelligence/`) | **금지** (guardrails 검사) | 금지 |
| 장애 대상 시스템 (`target-system/`) | 금지 | 금지 |
