# EXP-0038: OpenAI 다단계 도구 호출 품질

- 날짜: 2026-12-07
- 관련: EXP-0037, ADR-0021
- 도구: `experiments/tools/tool_call_probe.py`

## 질문

- `assistant-basic` 에이전트가 OpenAI 모델로 다단계·다도구 질의를 정확히 처리하는가
- 지시한 도구를 실제로 호출하는가, 호출 횟수는 과다한가

## 조건

| 항목 | 값 |
| --- | --- |
| 모델 | OpenAI `gpt-4o-mini` (`aiops-chat-small`) |
| 에이전트 | `assistant-basic` (max_steps 6) |
| 폴백 | 비활성 (`LLM_PROVIDER_FALLBACKS=`) |
| 질의 | 5종 × 2회 = 10건 |
| trace 귀속 | 응답 후 3초 대기, 증가분만 집계 |

| 질의 | 기대 |
| --- | --- |
| two-step-sum | `17*23+5` = 396, calculator |
| time-then-year | current_time → 연도 계산, 두 도구 |
| three-step-arithmetic | `(12+8)*3-7)/2` = 26.5, calculator |
| no-tool | 프랑스 수도 = 파리, 도구 0건 |
| divide-by-zero | 5/0 오류 설명, calculator |

## 결과

| 지표 | 값 |
| --- | --- |
| 응답 정확 | 10/10 |
| 기대 도구 포함 | 10/10 |
| 지연 p50 | 2,177ms |
| 도구 호출 합계 | 20회 (10건) |

| 질의 | 호출 수(2회 합) | 응답 예 |
| --- | --- | --- |
| two-step-sum | calculator 4 | `396` |
| time-then-year | current_time 2, calculator 2 | `2026` |
| three-step-arithmetic | calculator 4 | `26.5` |
| no-tool | 0 | `파리` |
| divide-by-zero | calculator 4 | `0으로 나누는 것은 정의되지 않아 오류` |

- time-then-year는 두 단계면 충분하지만 current_time·calculator를 2회씩 호출(중복 2회). 다른 질의는 단계 수에 근접.
- 첫 시도는 문자열 비교(`2026입니다.`)와 trace flush 지연으로 오탐·도구 귀속 오류 존재. 숫자 토큰 비교와 3초 대기로 수정.

## 해석

- OpenAI 경로에서 다단계·다도구·오류 설명·비도구 판단이 모두 정확.
- 도구 호출은 기대 도구를 모두 포함하지만, 시간 질의에서 중복 호출이 발생해 불필요한 지연·호출 비용 발생.
- p50 2.2초는 다단계 왕복 포함. 단일 도구(EXP-0037 1.4~3.5초)와 같은 범위.

## 한계와 위협 요인

- 질의 5종·2회. 도구 선택 오류·거절·6단계 초과는 미측정.
- trace 귀속은 시간 구간 기반. 동시 실행 시 오귀속 가능.
- `knowledge_search`는 코퍼스 의존으로 제외.
- 로컬 모델 비교는 사용자 지시로 미수행.

## 원시 데이터

- `experiments/runs/tool-quality-multistep4.json` (최종)
- 이전 시도: `tool-quality-multistep{,2,3}.json` (검사·귀속 수정 전, 폐기 표기)
- trace: `infra/otel/output/traces.jsonl`

## 재현 명령

```bash
make up && make llm-up && make exp-preflight
# LLM_PROVIDER_FALLBACKS= 후 llm-provider 재기동
python3 experiments/tools/tool_call_probe.py --runs 2 \
  --out experiments/runs/tool-quality-multistep4.json
```
