---
id: ADR-0035
title: 툴 일괄 실행 — 호출별 멱등 키와 분리된 배치 스레드 풀
status: accepted
tech: []
date: 2026-12-08
phase: Phase 16
supersedes:
---

## 문제

- 모델이 한 번의 응답에서 독립적인 툴 호출 여러 건을 요청해도 agent-orchestrator는 순차 실행해 전체 지연이 호출 수에 비례해 증가
- tool-runtime에는 단건 실행 API만 있어 호출 측이 병렬 실행·오류 집계를 직접 구현해야 함
- 병렬 실행을 툴 실행 스레드 풀에서 직접 수행하면 배치 작업이 실행 슬롯을 기다리는 교착 위험
- 일부 호출만 실패했을 때 전체 요청을 실패시키지 않고 호출별 결과를 보존할 필요

## 기존 방식

- `POST /v1/tool-executions` 단건 실행, `Idempotency-Key` 헤더 1개
- agent-orchestrator `AgentRunSaga`가 `completion.toolCalls()`를 순차 반복
- 툴 호출 오류는 HTTP 오류 또는 모델에 전달할 오류 결과로 변환

## 측정 근거

- `BatchToolExecutionServiceTests`의 장벽 툴: 두 호출이 모두 시작된 뒤에만 반환, 순차 실행이면 두 번째 호출 시작 불가
- 기존 단건 실행 지연·동시성 기준선은 EXP-0046의 MCP 실행 측정에 한정, 일괄 실행 지연은 미측정
- 기존 테스트: `cd target-system && ./gradlew :services:tool-runtime:test`

## 요구사항

- 최대 16건의 독립 호출을 병렬 실행하고 요청 순서로 결과 반환
- 호출별 `idempotency_key`로 개별 재시도·재사용
- 호출별 거절(미등록 툴·입력 오류·멱등 충돌)과 실행 실패(timeout·내부 오류·대기열 포화) 구분
- 요청 자체 오류(빈 목록·중복 `tool_call_id`)만 HTTP 400
- 배치 실행 풀과 툴 실행 풀 분리
- 기존 단건 실행 동작·계약 불변

## 단계 검토

| 항목 | 내용 |
| --- | --- |
| 현재 단계 | 고정 크기 플랫폼 스레드 풀과 `invokeAll` 직접 구현. 기술 단계표의 하위 단계(언어 표준 라이브러리)이며 메시징·워크플로 엔진 불필요 |
| 하위·대체 기술과 검토한 대안 | (1) 순차 실행 유지: 구현·계약 변경 0, 그러나 독립 호출 지연 합산 → 기각. (2) agent-orchestrator 내부 `CompletableFuture`: 모델 메시지 순서·예산·정책 판정과 병렬 실행이 결합돼 회귀 위험 큼 → API 계층으로 분리. (3) `CompletableFuture.allOf` + 공용 풀: 타임아웃·취소 전파와 호출별 결과 집계를 직접 구현해야 함, `invokeAll`이 순서 보존·완료 대기를 단순화 → 선택 |
| 상향 조건 | 배치 호출 수가 16을 넘거나 툴 실행 풀과 배치 풀의 자원 경합이 측정되면 큐·세마포어 분리 또는 비동기 실행기 검토. agent-orchestrator가 일괄 API를 소비해 지연 개선이 측정되면 모델 메시지 순서·예산 통합 검토 |

## 기술 후보

| 후보 | 장점 | 단점 | 측정 결과 |
| --- | --- | --- | --- |
| 호출별 키 + 배치 풀 `invokeAll` (선택) | 순서 보존, 호출별 결과, 기존 단건 서비스 재사용 | 일부 호출만 재실행 가능 | EXP-0064 |
| 순차 실행 | 변경 최소 | 지연 합산 | 미해당 |
| agent 내부 병렬화 | 왕복 1회 | 정책·예산·메시지 순서 결합 | 미도입 |
| Kafka·워크플로 엔진 | 대규모 비동기 | 게이트 기술, 현재 규모 과잉 | 미도입 |

## 선정 이유

- `BatchToolExecutionService`가 호출별 `IdempotencyKey`와 `ToolExecutionRequest`를 받아 기존 `ToolExecutionService.executeTool`을 재사용
- `batchToolExecutor`를 툴 실행 풀과 분리해 배치 스레드가 실행 슬롯을 점유한 채 대기하는 교착 방지
- `invokeAll`이 요청 순서를 유지하고 모든 작업 완료를 기다림
- `REJECTED`는 실행 기록 없음, `FAILED`·`TIMED_OUT`은 실행 기록 포함
- 배치 전체 멱등 키 대신 호출별 키: 부분 재시도에서 완료 호출 재사용

## 도입 결과

| 검사 | 명령 | 결과 |
| --- | --- | --- |
| 전체 툴 테스트 | `cd target-system && ./gradlew :services:tool-runtime:test` | 통과 |
| 동시 시작 | `BatchToolExecutionServiceTests` | 장벽 툴 2건 동시 시작, 결과 순서 `c1`,`c2` |
| 거절·실행 오류 | `BatchToolExecutionServiceTests` | `TOOL_NOT_FOUND`·`INVALID_TOOL_INPUT`·`TIMED_OUT` 항목 반환 |
| API | `BatchToolExecutionControllerTests` | 200, 400, 항목별 상태 |
| 최대 건수 | `BatchToolExecutionServiceTests` | 16건 이하 허용, 17건 400 |
| 계약 | `contracts/http/tool-runtime.openapi.yaml` | YAML 파서 통과 |

- 일괄 실행 지연·처리량은 미측정
- agent-orchestrator의 일괄 API 소비는 미구현

## 트레이드오프

- 배치 전체 멱등 키 부재: 재요청 시 완료 호출은 재사용하지만 일부 호출만 재실행 가능
- 최대 16건·배치 스레드 4개: 큰 배치는 실행 풀 대기 시간 증가
- `invokeAll`은 개별 호출 timeout을 넘는 전체 상한 부재

## 남은 한계

- agent-orchestrator가 순차 루프를 유지해 실제 Run 지연 개선 미검증
- 배치 큐 포화·백프레셔 미구현 (배치 풀 큐 무제한)
- 일괄 실행 지연 분포·동시성 한계 미측정

## 재현 조건

- 커밋: 이 ADR과 같은 PR
- 명령: `cd target-system && ./gradlew :services:tool-runtime:test`
- 계약: `contracts/http/tool-runtime.openapi.yaml` (`executeToolBatch`)
- 환경: JDK 21, 외부 서비스 의존 부재

## 결정 승인

소유자 승인 (2026-12-08): 구현과 검증 완료로 승인.
