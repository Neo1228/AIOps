---
id: ADR-0068
title: 에이전트 단계 한도 도달 시 최종 응답 1회 생성
status: accepted
tech: []
date: 2026-12-09
phase: Phase 16
supersedes:
---

## 문제

- `assistant-basic` Run이 `max_steps`(6)에 도달하면 Run은 INCOMPLETE(`MAX_STEPS_EXCEEDED`), output 0건
- chat-api의 저장 결과는 `agent step limit exceeded; split the request into smaller parts and retry` 오류뿐, 사용자 전달 값 0건
- 한도 도달 시점의 툴 결과 사용 0건

## 기존 방식

| 방식 | 한계 |
| --- | --- |
| 스텝 한도 도달 즉시 INCOMPLETE, output 0건 | 조회 완료 항목도 사용자에게 미전달 |
| 오류 문구로 요청 분할 안내 | 사용자가 같은 조회를 재실행, 토큰·지연 중복 |
| 스텝 한도 값 상향 | 한도를 올려도 한도 도달 시 같은 실패 재발 |

## 측정 근거

| Run | 스텝 구성 | 결과 | 원시 경로 |
| --- | --- | --- | --- |
| `d40c10d2-8532-4ed8-a46d-497df6132b80` | MODEL_CALL, `infra_metrics` ×2, MODEL_CALL, `latest_evidence` ×2 (6스텝) | INCOMPLETE, 응답 0건 | `docs/evidence/2026-12-09/step-limit/baseline-before-change.json` |
| `d655c475-da8c-4009-9e1d-61294cbaa4f8` | MODEL_CALL, `infra_metrics` ×5 (6스텝) | INCOMPLETE, 응답 0건 | 같은 파일 |

- 두 Run 모두 사용자 표시 응답 0건
- 재현 명령과 변경 후 측정: EXP-0092

## 요구사항

- 한도 도달 Run도 모인 툴 결과로 사용자 응답 1개 생성
- 응답 생성 실패 시 기존 동작(output 0건, INCOMPLETE) 유지, FAILED 전환 0건
- 쿼터 보상 규칙 유지: 실제 사용량 capture, 해제 0건
- 규칙으로 풀리는 판단(한도 비교, 툴 결과 존재 확인)은 일반 코드 (R5)

## 단계 검토

| 항목 | 내용 |
| --- | --- |
| 현재 단계 | 에이전트 루프 종료 처리 L1: 한도 도달 즉시 중단 (오류만 반환) |
| 하위·대체 기술과 검토한 대안 | 한도 값만 상향(L0): 한도 도달 시 같은 실패 재발, 값 선택 근거 없음 → 부족. 오류만 반환(현재): 조회 완료 값 폐기 → 부족. 툴 없는 최종 호출 1회(L2): 추가 모델 호출 1회, 구현 규모 사가 한 곳 → 충족. 요약 후 계속 실행(L3): 별도 요약 호출과 재시작 상태 필요, 사가 상태 모델 확장 → 과잉 |
| 상향 조건 | 최종 호출 후에도 사용자가 같은 요청을 반복 분할하는 비율이 높거나, 최종 응답이 도구 결과를 왜곡한 사례가 측정되면 요약 후 계속 실행(L3) 검토. 현재 측정 0건 |

## 기술 후보

| 후보 | 장점 | 단점 | 측정 결과 |
| --- | --- | --- | --- |
| 한도 값만 상향 | 변경 1줄 | 한도 도달 시 같은 실패, 비용 상한 약화 | 개정 프롬프트에서 한도 6·10 모두 5스텝 완료(EXP-0092). 프롬프트 개정 전 한도 10 단독 효과는 미측정 |
| 오류만 반환 (현재) | 추가 호출 0건 | 조회 값 폐기 | 베이스라인 2건 응답 0건 |
| **툴 없는 최종 호출 1회** | **조회 값 활용, 추가 호출 최대 1회, 업계 SDK와 동일 방향** | 한도 초과 스텝 1개, 추가 토큰 | EXP-0092 한도 3 구성 5/5 응답 |
| 요약 후 계속 실행 | 긴 작업 완주 가능 | 요약 호출·재시작 상태 필요, R13 과잉 | 미측정 |

## 선정 이유

- Claude Agent SDK는 `max_turns`에 최종 텍스트 응답용 1턴을 더하지 않으면 `error_max_turns`로 끝나 최종 응답이 없다고 기술 ([agent-loop](https://platform.claude.com/docs/en/agent-sdk/agent-loop))
- OpenAI Agents SDK는 `max_turns` 초과 시 `MaxTurnsExceeded`를 올리고 `error_handlers={"max_turns": ...}`로 제어된 최종 출력 반환 가능 ([running_agents](https://github.com/openai/openai-agents-python/blob/main/docs/running_agents.md))
- LangGraph는 `recursion_limit`에서 `GraphRecursionError`를 올림 ([graph-api](https://docs.langchain.com/oss/python/langgraph/graph-api)), Vercel AI SDK는 `stopWhen`·`prepareStep`으로 도구 없는 마지막 단계 강제 가능 ([tools-and-tool-calling](https://sdk.vercel.ai/docs/ai-sdk-core/tools-and-tool-calling))
- ADR-0026은 "오케스트레이터가 임의 출력 생성"을 기각(실제 결과 아님). 이 결정의 output은 실제 툴 결과를 입력으로 한 실제 모델 응답이며 임의 생성이 아님. ADR-0026의 output 0건 경로(`AGENT_RUN_INCOMPLETE`)는 유지하고 output 존재 경로만 추가
- 네 SDK 모두 한도에서 정지하되 마지막 응답 경로를 별도로 제공: 같은 방향의 최소 구현으로 툴 없는 최종 호출 1회 채택
- 한도 내 낭비 감소를 위해 `assistant-basic` 프롬프트에 독립 툴 호출 묶음·중복 호출 금지 한 문장 추가, 한도 6 → 10 (이전 실패 Run 기준 2라운드 ×2호출이 6스텝 소진)

## 결정

- 사가: `stepCount >= maxSteps`이고 TOOL 메시지가 1건 이상이면 `tools=[]` + 영어 지시 시스템 메시지(`AgentRunSaga.STEP_LIMIT_INSTRUCTION`)로 모델 1회 호출
- 최종 호출은 `max_steps` 초과 MODEL_CALL 스텝으로 기록, 토큰은 Run 사용량에 포함해 capture
- 한도로 실행되지 못한 툴 호출(마지막 어시스턴트 툴 호출 메시지의 결과 없는 항목)에는 `tool error STEP_LIMIT_REACHED: ...` 결과를 붙여 모델 API 메시지 쌍 유지
- 성공(비어 있지 않은 최종 응답): INCOMPLETE(`MAX_STEPS_EXCEEDED`) + output = 응답
- 실패·툴 호출 응답·빈 응답·툴 결과 0건: output 0건, INCOMPLETE 유지 (FAILED 전환 0건), 실패한 호출 사용량은 기록된 만큼만 capture
- 호출 시간 상한 = Run 마감까지 남은 시간(`remaining()`), 마감 경과 시 기존대로 FAILED(`UPSTREAM_TIMEOUT`)
- 계약: `agent-orchestrator.openapi.yaml`·`common.yaml`의 MAX_STEPS_EXCEEDED output 규칙 갱신
- chat-api: INCOMPLETE + `MAX_STEPS_EXCEEDED` + output 존재 → 오류 아닌 COMPLETED 어시스턴트 메시지, 본문 뒤에 `※ 단계 한도로 일부 항목은 조회하지 못했습니다. 남은 항목은 다시 요청해 주세요.` 추가. output 0건 → 기존 오류 유지. `OUTPUT_LIMIT_REACHED`는 기존 동작
- V20 migration: `assistant-basic` `max_steps` 6 → 10, 시스템 프롬프트에 `Batch independent tool calls in one turn, and do not repeat a tool call with the same arguments.` 추가. 다른 에이전트 불변

## 도입 결과

| 항목 | 변경 전 | 변경 후 | 원시 경로 |
| --- | --- | --- | --- |
| 한도 도달 시 사용자 응답 (한도 3 구성, 같은 프롬프트, N=5) | 0건 (베이스라인 Run 2건은 한도 6 구성) | 5/5 응답, 안내 문구 5/5 | `docs/evidence/2026-12-09/step-limit/basic-max3.json` |
| 한도 도달 Run 쿼터 | capture | capture, 최종 호출 토큰 포함 (3078 = 1821+63+1054+140) | `quota-capture-max3.txt` |
| 도구 결과 없는 한도 도달 (`assistant-step-limited`, N=5) | 오류 5/5 | 오류 5/5 (추가 호출 0건, 의도된 동일 동작) | `step-limited-max1.json` |
| 한도 10 구성 + 프롬프트 개정 (N=5) | 베이스라인 Run 2건 INCOMPLETE | 5/5 COMPLETED, 5스텝 | `basic-max10.json` |

- 조건 차이 주의: 베이스라인 Run은 프롬프트 개정 전·한도 6, 변경 후 구성은 프롬프트 개정 후. 한도 6 구성에서도 개정 프롬프트는 4/5 COMPLETED 5스텝 (1건은 usage-service 호출 timeout, 상세 EXP-0092)
- 상세 표·지연·토큰: `docs/experiments/0092-agent-step-limit.md`

## 트레이드오프

- 한도 도달 Run당 모델 호출 최대 1회 추가, 한도 초과 스텝 1개 (스텝 수 = max_steps + 1)
- 부분 응답이 한도로 미조회된 항목을 모델이 서술하는 방식이라 서술 정확도는 모델에 의존 (자동 검증 없음)
- chat-api 메시지 상태는 COMPLETED이므로 한도 도달 여부는 본문 안내 문구와 Run의 `incomplete_reason`으로만 구분

## 남은 한계

- 최종 호출 자체가 실패하는 경로는 단위 테스트로만 검증, 실제 스택 실패 주입 미측정
- 모델이 최종 호출에서도 툴을 요청하거나 빈 응답이면 기존 오류 유지
- 안내 문구가 한국어 고정 (사용자 언어 미반영)
- `OUTPUT_LIMIT_REACHED` 본문에는 안내 문구 미추가

## 재현 조건

```bash
cd target-system && ./gradlew :services:agent-orchestrator:test :services:chat-api:test --console=plain -q
docker compose -p aiops -f infra/compose.yaml build agent-orchestrator chat-api
docker compose -p aiops -f infra/compose.yaml up -d agent-orchestrator chat-api
python3 docs/evidence/2026-12-09/step-limit/probe.py --agent-id 00000000-0000-4000-8000-000000000101 --label basic-max10 --runs 5 --out /tmp/step-limit
```

## 개정 (2026-12-09): 출력 한도 안내

- `OUTPUT_LIMIT_REACHED` 잘린 답변에도 chat-api의 길이 한도 안내 문구 추가 (오류 없는 답변으로 저장)
- 검증: `HttpAgentOrchestratorTests.outputLimitRunKeepsTruncatedOutputWithTruncationNotice`
