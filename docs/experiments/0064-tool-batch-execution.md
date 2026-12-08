# EXP-0064: 툴 일괄 실행

- 날짜: 2026-12-08
- Phase / 작업: 툴 일괄 실행 API
- 대상: `POST /v1/tool-executions/batch`, `BatchToolExecutionService`

## 질문

- 독립적인 툴 호출이 실제로 병렬 시작하는가
- 호출별 거절·timeout이 다른 호출 결과에 영향을 주지 않는가
- 응답 순서가 요청 순서와 같은가
- 중복 `tool_call_id`와 빈 목록을 요청 오류로 구분하는가

## 원시 데이터

- `target-system/services/tool-runtime/build/test-results/test/`
- `BatchToolExecutionServiceTests`, `BatchToolExecutionControllerTests`
- 계약: `contracts/http/tool-runtime.openapi.yaml` (`executeToolBatch`)

## 재현 명령

```bash
cd target-system
./gradlew :services:tool-runtime:test --console=plain
./gradlew :services:tool-runtime:test --tests '*BatchToolExecutionServiceTests' --tests '*BatchToolExecutionControllerTests' --console=plain
```

## 결과

| 항목 | 결과 |
| --- | --- |
| 동시 시작 | 장벽 툴 2건 모두 시작한 뒤 반환 |
| 응답 순서 | `c1`, `c2` |
| 미등록 툴 | 항목 `REJECTED`, `TOOL_NOT_FOUND` |
| 입력 오류 | 항목 `REJECTED`, `INVALID_TOOL_INPUT` |
| timeout | 항목 `TIMED_OUT`, 실행 기록 포함 |
| 성공·거절 혼합 | 200, 성공 항목 `COMPLETED` 유지 |
| 중복 `tool_call_id` | 400 `INVALID_REQUEST` |
| 빈 목록 | 400 `INVALID_REQUEST` |
| 17건 | 400 `INVALID_REQUEST` (최대 16) |
| 전체 툴 테스트 | 통과 |

## 해석

- 배치 스레드 2개에서 두 호출 동시 시작 (장벽 대기 성립)
- 호출별 멱등 키로 개별 실행 기록 유지
- 항목별 상태로 부분 실패를 표현

## 한계

- 일괄 실행 지연·처리량 미측정
- agent-orchestrator의 배치 API 소비 0건
- 최대 16건 초과·배치 큐 포화 시험 0건
