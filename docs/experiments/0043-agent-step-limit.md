# EXP-0043: 단계 한도 초과와 도구 입력 오류 복구

- 날짜: 2026-12-08
- 관련: ADR-0026
- 도구: `experiments/tools/agent_failure_probe.py`

## 질문

- `max_steps` 초과 시 오케스트레이터가 계약대로 INCOMPLETE를 반환하는가
- chat-api가 출력 없는 INCOMPLETE를 사용자에게 올바르게 전달하는가
- 도구 입력 오류에서 에이전트가 복구해 설명하는가

## 조건

| 항목 | 값 |
| --- | --- |
| 에이전트 | `assistant-step-limited`(max_steps 1, calculator) / `assistant-basic` |
| 모델 | OpenAI `gpt-4o-mini` |
| 폴백 | 비활성 |
| 반복 | 2회 |

## 결과

### 오케스트레이터 직접 호출

| 케이스 | 상태 | 사유 | 지연 | 출력 |
| --- | --- | --- | --- | --- |
| max-steps | INCOMPLETE | MAX_STEPS_EXCEEDED | 1.12~1.38초 | null |
| invalid-tool-input | COMPLETED | — | 4.14~4.92초 | 오류 설명 |

- 4/4 기대 상태·사유 일치.

### chat-api

| 시점 | 응답 |
| --- | --- |
| 수정 전 | 502 `UPSTREAM_UNAVAILABLE`, `upstream response misses output` |
| 수정 후 | 201, assistant `FAILED`, `error.code=AGENT_RUN_INCOMPLETE`, `message=agent run incomplete: MAX_STEPS_EXCEEDED` |

- 수정 후 원시 응답: `experiments/runs/agent-failure-chat.json`.

## 해석

- 오케스트레이터의 단계 한도 종료는 계약 준수. 출력이 없으므로 chat-api가 502로 오인하던 통합 결함 수정.
- 이제 사용자는 201 응답과 FAILED 메시지·전용 오류 코드로 단계 한도 초과를 확인 가능.
- 도구 입력 오류(0으로 나누기)는 COMPLETED로 복구되어 한 문장 설명 반환.

## 한계와 위협 요인

- 단계 제한 에이전트는 실험용 시드(max_steps 1)다. 실제 6단계 초과는 도구 반복이 많아야 하므로 별도 유도 필요.
- 2회 반복.
- chat-api 오류 코드의 HTTP 대표 상태(500)는 저장 값이며 실제 응답 201.

## 원시 데이터

- `experiments/runs/agent-failure.json` (오케스트레이터 직접)
- `experiments/runs/agent-failure-chat.json` (chat-api)
- DB 스키마: `orchestrator`(agent_definition V7)

## 재현 명령

```bash
make up && make llm-up && make exp-preflight
python3 experiments/tools/agent_failure_probe.py --runs 2 --out experiments/runs/agent-failure.json
# chat-api: POST /v1/conversations(agent 00000000-0000-4000-8000-000000000103) 후 메시지 전송
```
