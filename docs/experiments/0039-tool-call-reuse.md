# EXP-0039: 동일 도구 호출 재사용

- 날짜: 2026-12-08
- 관련: ADR-0023, EXP-0038
- 도구: `experiments/tools/tool_call_probe.py`

## 질문

- 같은 Run에서 같은 도구를 같은 인자로 반복 호출할 때 도구를 다시 실행하지 않는가
- 재사용이 응답 정확도·도구 준수·지연을 해치지 않는가

## 변경

- `AgentRunSaga`가 Run 단위로 `toolName + 정규화 인자` 캐시를 유지
- 중복 호출은 `tool-runtime` 실행·AgentStep 생성 없이 이전 결과를 모델 메시지로 전달
- 허용 목록 밖 도구는 기존처럼 거부, 캐시 미적용

## 결과

| 항목 | 값 |
| --- | --- |
| 단위 시험 | 동일 호출 2번째가 도구 실행 1회로 축소 |
| 요청 | 5종 × 2회 = 10건 |
| 응답 정확 | 10/10 |
| 기대 도구 포함 | 9/10 |
| 서버 도구 실행 | 10회 |
| 지연 p50 | 2,441ms |

| 질의 | 도구 실행(2회 합) |
| --- | --- |
| two-step-sum | calculator 1 |
| time-then-year | 3 + 2 |
| three-step-arithmetic | calculator 2 |
| no-tool | 0 |
| divide-by-zero | calculator 2 |

- two-step-sum 1건은 도구 없이 정신 계산으로 396을 답해 도구 준수 실패.
- time-then-year run 1은 `current_time`·`calculator`를 3회 실행. 인자가 다른 호출 또는 모델 반복.

## 해석

- 동일 인자 중복은 도구 실행에서 제거(단위 시험). 런타임에서도 시간 질의 실행 횟수가 4~5회(클라이언트+서버 span 기준)에서 2~3회(서버 실행 기준)로 축소.
- 남은 비효율은 **도구 미사용**과 **인자가 다른 반복**. 프롬프트·과제 설계로 다룰 대상.
- 지연 p50은 2.44초로 변경 전 2.18초보다 높지만 표본 10건·빌드 차이로 우열 판정 불가.

## 한계와 위협 요인

- 변경 전후 동일 빌드 비교 미해당. 변경 전 수치는 클라이언트+서버 span 합계.
- 표본 10건. 도구 실행 시간 비중이 작아 지연 차이 검출에 부족.
- 인자 정규화는 맵 키 정렬 기준. 부동소수 표현 차이는 별도 처리 0건.
- 부작용 도구에는 적용 금지. 현재 허용 도구는 읽기 전용.

## 원시 데이터

- `experiments/runs/tool-quality-dedupe2.json` (서버 실행 기준, 최종)
- `experiments/runs/tool-quality-dedupe.json` (span 합계 기준)
- `experiments/runs/tool-quality-multistep4.json` (변경 전, EXP-0038)
- 단위 시험: `AgentRunSagaTests.reusesIdenticalToolCallWithoutExecutingAgain`

## 재현 명령

```bash
cd target-system && ./gradlew :services:agent-orchestrator:test --tests '*AgentRunSagaTests'
make up && make llm-up && make exp-preflight
# LLM_PROVIDER_FALLBACKS= 후 llm-provider 재기동
python3 experiments/tools/tool_call_probe.py --runs 2 \
  --out experiments/runs/tool-quality-dedupe2.json
```
