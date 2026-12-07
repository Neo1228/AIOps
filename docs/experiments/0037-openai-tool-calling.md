# EXP-0037: OpenAI 도구 호출 경로

- 날짜: 2026-12-07
- 관련: ADR-0021, EXP-0036
- 목적: OpenAI 기본 제공자에서 에이전트 도구 호출이 동작하는지 확인 (로컬 비교 없음)

## 질문

- `assistant-basic` 에이전트가 OpenAI 모델로 `calculator`·`current_time` 도구를 호출하고 정확한 답을 내는가
- 도구 호출이 trace에 남는가

## 조건

| 항목 | 값 |
| --- | --- |
| 모델 | OpenAI `gpt-4o-mini` (`aiops-chat-small`) |
| 에이전트 | `assistant-basic` (allowed: calculator, knowledge_search, current_time, max_steps 6) |
| 폴백 | 비활성 (`LLM_PROVIDER_FALLBACKS=`) — 기본 제공자 고정 |
| 요청 | 계산 1건, 현재 시각 1건 |

## 결과

| 질의 | 응답 | 지연 | 상태 |
| --- | --- | --- | --- |
| `17*23` 계산기 도구 | `391` | 3.48초 | COMPLETED |
| 현재 시각 current_time | `2026-12-07T12:55:30Z` | 1.40초 | COMPLETED |

- trace `gen_ai.tool.name` span: `calculator` 2, `current_time` 2 (클라이언트·서버 span). 최근 20분 구간 집계.

## 해석

- OpenAI 경로에서 도구 호출·응답 정상 동작. 계산 결과·시각 형식 정확.
- 계산 시간 3.48초는 도구 왕복 + 모델 2회 호출(계획·최종) 포함.
- 폴백을 끈 상태라 로컬 응답 혼입 0건.

## 한계와 위협 요인

- 질의 2건. 도구 선택 정확도·거절·다단계 도구 호출 미측정.
- `knowledge_search`는 코퍼스 의존이라 제외.
- 로컬 모델과의 품질 비교는 사용자 지시로 미수행.
- trace span 상태 코드는 미설정(도구 계측 규약). 성공 여부는 응답과 span 존재로 판정.

## 원시 데이터

- `experiments/runs/provider-tool-live/current-time-response.json`
- `experiments/runs/provider-tool-live/tool-spans.json`
- 대화 `5679b44d-5e21-431c-9274-b98b2c89af31`
- trace: `infra/otel/output/traces.jsonl` (최근 구간)

## 재현 명령

```bash
make up && make llm-up && make exp-preflight
# LLM_PROVIDER_FALLBACKS= 후 llm-provider 재기동
curl -s -X POST http://127.0.0.1:8080/v1/conversations \
  -H 'content-type: application/json' -H "Idempotency-Key: $(uuidgen)" \
  -d '{"workspace_id":"00000000-0000-4000-8000-000000000001","agent_id":"00000000-0000-4000-8000-000000000101"}'
curl -s -X POST http://127.0.0.1:8080/v1/conversations/<id>/messages \
  -H 'content-type: application/json' -H "Idempotency-Key: $(uuidgen)" \
  -d '{"content":"17*23을 계산기 도구로 계산해 결과 숫자만 답해."}'
```
