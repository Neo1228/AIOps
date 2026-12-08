---
id: ADR-0026
title: 미완료 Agent Run의 chat-api 표현 — 201·FAILED·AGENT_RUN_INCOMPLETE
status: accepted
tech: []
date: 2026-12-08
phase: P17
supersedes:
---

## 문제

- agent-orchestrator는 단계 한도 초과 시 계약대로 `INCOMPLETE`·`MAX_STEPS_EXCEEDED`·`output=null` 반환.
- chat-api는 출력 없는 INCOMPLETE를 하위 오류로 보고 502 `UPSTREAM_UNAVAILABLE` 반환. 사용자는 단계 한도 초과를 알 수 없고, 오류 분류도 오분류.

## 기존 방식

- `HttpAgentOrchestrator.toReply`: INCOMPLETE라도 output.content가 없으면 `upstream response misses output` 502
- 메시지 상태: assistant IN_PROGRESS → COMPLETED | FAILED | OUTCOME_UNKNOWN

## 측정 근거

| 항목 | 값 | 출처 |
| --- | --- | --- |
| 오케스트레이터 계약 | INCOMPLETE·MAX_STEPS_EXCEEDED·output null, 2/2 | EXP-0043 |
| 수정 전 chat-api | 502 UPSTREAM_UNAVAILABLE | EXP-0043 |
| 수정 후 chat-api | 201, assistant FAILED, AGENT_RUN_INCOMPLETE | EXP-0043 |
| 도구 입력 오류 복구 | COMPLETED 2/2, 오류 설명 | EXP-0043 |

## 요구사항

- 출력 없는 INCOMPLETE는 201 응답을 유지하고 assistant 메시지를 FAILED로 저장
- 오류 코드 `AGENT_RUN_INCOMPLETE`, 메시지에 `incomplete_reason` 포함
- 계약 ErrorCode enum에 코드 추가, chat-api ErrorCode 부분 집합 갱신
- 새 인프라 0건

## 단계 검토

| 항목 | 내용 |
| --- | --- |
| 현재 단계 | 출력 없는 INCOMPLETE를 502로 오인 |
| 하위·대체 기술과 검토한 대안 | (1) 오케스트레이터가 임의 출력 생성: 실제 결과 아님, 기각. (2) 502 유지: 사용자·분류 오도. (3) 201+FAILED+전용 코드(채택): 계약의 “201 = COMPLETED 또는 INCOMPLETE” 유지, 원인 표시. (4) 새 MessageStatus INCOMPLETE: DB·API·대사 확장 비용, 보류 |
| 상향 조건 | incomplete_reason별 사용자 조치가 달라지면(재시도·입력 축소 안내) 별도 상태·API 필드 검토 |

## 기술 후보

| 후보 | 판단 |
| --- | --- |
| FAILED + 전용 오류 코드 | 채택. 기존 상태 전이 재사용 |
| 새 MessageStatus | 보류. 소비자 계약 확장 |
| 출력 대체 | 기각. 결과 왜곡 |

## 선정 이유

- 기존 메시지 상태·전이 표를 바꾸지 않고 단계 한도 초과 노출.
- 201 응답으로 Run 종료 사실을 유지하고, 메시지 오류로 원인 전달.
- 오류 코드 계약·분류를 일관되게 확장.

## 도입 결과

- chat-api 201, assistant FAILED, `AGENT_RUN_INCOMPLETE`·`MAX_STEPS_EXCEEDED` 표시, 사용자 안내 “split the request … retry”.
- 오케스트레이터 단계 한도 동작 변경 0건. 도구 입력 오류는 기존처럼 COMPLETED.

## 트레이드오프

- 소비자는 FAILED 메시지와 오류 코드 처리 필요.
- `AGENT_RUN_INCOMPLETE`의 HTTP 대표 상태 500은 저장된 오류의 대체 값이며 실제 응답 201.

## 남은 한계

- 단계 한도 초과를 사용자 재시도 정책 미연결.
- OUTPUT_LIMIT_REACHED의 부분 출력은 기존처럼 COMPLETED로 전달.

## 재현 조건

```bash
cd target-system && ./gradlew :services:chat-api:test
make up && make llm-up && make exp-preflight
python3 experiments/tools/agent_failure_probe.py --runs 2 --out experiments/runs/agent-failure.json
```
