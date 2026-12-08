# EXP-0044: 실제 6단계 초과와 사용자 안내

- 날짜: 2026-12-08
- 관련: ADR-0026, EXP-0043
- 도구: `experiments/tools/agent_failure_probe.py`

## 질문

- `assistant-basic`(max_steps 6)에서 실제로 단계 한도를 초과시킬 수 있는가
- chat-api가 그 종료를 사용자 안내 문구로 전달하는가

## 조건

| 항목 | 값 |
| --- | --- |
| 에이전트 | `assistant-basic`(max_steps 6), `assistant-step-limited`(max_steps 1) |
| 모델 | OpenAI `gpt-4o-mini` |
| 유도 프롬프트 | 8개 산술식을 각각 계산해 `n: 값`으로 출력 요구 |
| 반복 | 2회 |

## 결과

| 케이스 | 상태 | 사유 | 지연 |
| --- | --- | --- | --- |
| max-steps(시드) | INCOMPLETE | MAX_STEPS_EXCEEDED | 1.08~1.48초 |
| six-step-induction | INCOMPLETE | MAX_STEPS_EXCEEDED | 2.32~2.45초 |
| invalid-tool-input | COMPLETED | — | 4.20~4.67초 |

- 6/6 기대 상태·사유 일치.
- chat-api 응답: 201, assistant `FAILED`, `AGENT_RUN_INCOMPLETE`,
  `message=agent step limit exceeded; split the request into smaller parts and retry`.

## 해석

- 8개 계산 요구가 도구 호출을 6단계 넘게 만들어 실제 max_steps 초과 유도(2/2).
- chat-api는 201을 유지하고 사용자에게 요청 분할·재시도 안내 전달.
- 도구 입력 오류는 단계 초과와 분리되어 COMPLETED·설명으로 복구.

## 한계와 위협 요인

- 2회 반복, 단일 프롬프트.
- 모델·프롬프트에 따라 단계 수 변동. 8개 요구의 항상 초과 보장은 미확정.
- 안내 문구는 영어 고정.

## 원시 데이터

- `experiments/runs/agent-failure2.json`
- `experiments/runs/agent-step6-chat.json`
- 이전: `experiments/runs/agent-failure.json`, `agent-failure-chat.json`

## 재현 명령

```bash
make up && make llm-up && make exp-preflight
python3 experiments/tools/agent_failure_probe.py --runs 2 --out experiments/runs/agent-failure2.json
```
