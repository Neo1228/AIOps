---
id: ADR-0036
title: agent-orchestrator 다중 툴 호출의 일괄 실행 소비
status: accepted
tech: []
date: 2026-12-08
phase: Phase 16
supersedes:
---

## 문제

- 모델이 한 응답에서 독립적인 툴 호출 2건 이상을 요청해도 agent-orchestrator는 순차 실행해 지연이 호출 수에 비례
- tool-runtime에 일괄 실행 API(ADR-0035)가 있으나 소비자가 없어 실제 Run 지연 개선 미검증
- 일괄 실행 도입 시 스텝 저장·정책 거절·모델 메시지 순서·실패 시 Run 종료를 기존 사가 의미와 맞춰야 함

## 기존 방식

- `AgentRunSaga.modelStep`이 `completion.toolCalls()`를 순차 반복
- 각 호출마다 스텝 생성, 허용·정책 검사, 단건 `executeTool`, 스텝 완료, 모델 메시지 추가
- 한 호출의 시스템 장애가 나면 그 지점에서 Run FAILED

## 측정 근거

- 기존 다중 호출 순차 실행 지연 기준선 0건 (모델이 다중 호출을 반환한 실행 0건)
- `AgentRunSagaTests`의 단건 호출 경로 37건 통과로 기존 의미 보존 확인
- 일괄 실행 소비 지연은 미측정

## 요구사항

- 2건 이상 툴 호출을 tool-runtime 일괄 API로 실행
- 스텝 ID를 호출별 멱등 키로 사용
- 정책 거절·허용 목록 밖 호출은 실행 대상에서 제외하고 오류 결과를 모델에 전달
- 모델 메시지의 tool 결과 순서를 원래 호출 순서로 유지
- 일괄 요청 자체 실패는 기존과 같이 Run FAILED·쿼터 해제
- 단건·예산 부족·Run 마감 임박 경로는 기존 순차 실행 유지

## 단계 검토

| 항목 | 내용 |
| --- | --- |
| 현재 단계 | tool-runtime 일괄 API 소비. 새 인프라 없이 기존 HTTP 계약과 플랫폼 스레드 사용 |
| 하위·대체 기술과 검토한 대안 | (1) 순차 유지: 회귀 위험 0, 지연 합산 → 기각. (2) orchestrator가 `CompletableFuture`로 단건 API 병렬 호출: 관측 span·정책·메시지 순서를 직접 관리해야 하고 tool-runtime 부하 분산 이점 없음 → 기각. (3) 일괄 API 소비: 호출별 멱등·항목 상태를 tool-runtime이 책임, 스텝 ID 재사용 → 선택 |
| 상향 조건 | 일괄 실행 지연이 순차 대비 개선되지 않거나 추적 span의 배치 단위 기록이 분석에 부족하면 호출별 HTTP 병렬화·개별 span 보강 검토. 모델이 17건 이상 툴 호출을 반환하면 청크 분할 검토 |

## 기술 후보

| 후보 | 장점 | 단점 | 측정 결과 |
| --- | --- | --- | --- |
| 일괄 API 소비 (선택) | 호출별 멱등·항목 상태 재사용, 순서 보존 | 배치 전체 장애 시 미실행 호출 없음, span 단위 한계 | EXP-0065 |
| 순차 유지 | 변경 최소 | 지연 합산 | 미해당 |
| orchestrator 내부 병렬 HTTP | 기존 단건 API 재사용 | 정책·메시지·예산 결합, 관측 중복 | 미도입 |
| 메시징 기반 비동기 툴 | 대규모 처리 | 게이트 기술, 현재 Run 동기 구조와 불일치 | 미도입 |

## 선정 이유

- `ToolClient.executeTools`가 tool-runtime 일괄 API를 호출하고 `ToolBatchResult`로 항목 상태를 전달
- `AgentRunSaga.toolSteps`가 실행 가능 호출만 모아 일괄 실행하고, 준비된 호출 순서대로 모델 메시지 추가
- 정책 거절은 스텝 FAILED·오류 메시지로 유지하고 실행 대상에서 제외
- 일괄 요청 자체 실패는 모든 실행 스텝을 실패 처리하고 Run FAILED·쿼터 해제
- 예산 여유가 없거나 단건이면 기존 `toolStep` 경로로 폴백

## 도입 결과

| 검사 | 명령 | 결과 |
| --- | --- | --- |
| 사가 테스트 | `cd target-system && ./gradlew :services:agent-orchestrator:test --tests '*AgentRunSagaTests'` | 37건 통과 |
| 다중 호출 | `executesMultipleToolCallsInOneBatchAndPreservesResultOrder` | 일괄 1회, 호출 순서 `call_1`,`call_time`, 결과 메시지 순서 동일 |
| 정책 거절 | `batchKeepsPolicyRejectionAndExecutesRemainingCall` | 거절 1건 제외, 계산기 1건 실행, 스텝 FAILED·COMPLETED |
| 일괄 실패 | `batchRequestFailureFailsRunAndMarksExecutableSteps` | Run FAILED, 스텝 TIMED_OUT, 쿼터 해제 |
| HTTP 계약 | `HttpDownstreamClientsTests` | `/v1/tool-executions/batch` 본문·항목 상태 매핑 |
| 전체 검사 | `make check` | 통과 |

- 실제 스택에서 일괄 실행 지연·처리량은 미측정
- 다중 툴 호출 실행의 quota 사용량 변화는 미측정

## 트레이드오프

- 일괄 요청 자체가 실패하면 일부 툴의 기실행 가능성 (호출별 멱등 키로 재시도 완화)
- `TracedToolClient`의 호출별 span 지속 시간은 배치 전체 시간으로 기록, 실제 호출별 시간은 tool-runtime span 의존
- 16건 초과·예산 부족 시 순차 경로로 폴백해 일부 실행의 병렬 이점 부재

## 남은 한계

- 실제 스택 E2E 일괄 실행 0건 (테스트 대역·HTTP 단위 검증)
- 일괄 호출의 부하·지연 분포 미측정
- 호출별 span 지속 시간 정확도 미검증
- 17건 이상 다중 호출의 청크 실행 미구현

## 재현 조건

- 커밋: 이 ADR과 같은 PR
- 명령: `cd target-system && ./gradlew :services:agent-orchestrator:test`
- 계약: `contracts/http/tool-runtime.openapi.yaml` (`executeToolBatch`)
- 환경: JDK 21, 테스트 대역 사용

## 결정 승인

소유자 승인 (2026-12-08): 구현과 검증 완료로 승인.
