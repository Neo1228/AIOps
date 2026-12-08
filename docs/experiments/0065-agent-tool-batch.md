# EXP-0065: agent-orchestrator 일괄 툴 실행 소비

- 날짜: 2026-12-08
- Phase / 작업: 다중 툴 호출 일괄 실행
- 대상: `AgentRunSaga.toolSteps`, `HttpToolClient.executeTools`

## 질문

- 모델이 반환한 툴 호출 2건을 일괄 API 1회로 실행하는가
- 정책 거절 호출을 제외하고 나머지를 실행하는가
- 모델 메시지의 tool 결과 순서가 원래 호출 순서와 같은가
- 일괄 요청 자체 실패 시 Run이 FAILED·쿼터 해제로 끝나는가

## 원시 데이터

- `target-system/services/agent-orchestrator/build/test-results/test/`
- `AgentRunSagaTests`, `HttpDownstreamClientsTests`
- 계약: `contracts/http/tool-runtime.openapi.yaml` (`executeToolBatch`)

## 재현 명령

```bash
cd target-system
./gradlew :services:agent-orchestrator:test --console=plain
./gradlew :services:agent-orchestrator:test --tests '*AgentRunSagaTests' --tests '*HttpDownstreamClientsTests' --console=plain
```

## 결과

| 항목 | 결과 |
| --- | --- |
| 다중 호출 | 일괄 실행 1회, 호출 2건 |
| 호출 순서 | `call_1`, `call_time` |
| tool 메시지 순서 | `call_1`, `call_time` |
| 정책 거절 | 거절 1건 제외, calculator 1건 실행 |
| 스텝 상태 | 거절 FAILED, 실행 COMPLETED |
| 일괄 실패 | Run FAILED, 스텝 TIMED_OUT, 쿼터 해제 |
| HTTP 본문 | `/v1/tool-executions/batch`, 호출별 `idempotency_key` |
| 기존 단건 경로 | 사가 테스트 37건 통과 |
| 전체 검사 | `make check` 통과 |

## 해석

- 2건 이상 호출은 `ToolClient.executeTools`로 전달
- 실행 가능 호출만 일괄 요청에 포함
- 준비된 호출 순서대로 모델 tool 메시지 추가
- 일괄 실패는 기존 단건 시스템 장애와 같은 Run 종료 경로

## 한계

- 실제 스택 E2E 일괄 실행 0건 (테스트 대역·HTTP 단위)
- 일괄 실행 지연·처리량 미측정
- 호출별 span 지속 시간은 배치 전체 시간
- 17건 이상 다중 호출의 청크 실행 0건
