# EXP-0050: OpenAI 도구 준수 기준선

- 날짜: 2026-12-08
- Phase / 작업: 도구 준수 재측정 (EXP-0045 후속)
- 모델: `aiops-chat-small` → `gpt-4o-mini` (OpenAI)
- 프로브: `experiments/tools/tool_call_probe.py` (기대 도구·기대 호출 횟수 수정본)

## 질문

- 수정된 프로브로 OpenAI 모델의 도구 선택·준수 기준선은 얼마인가
- 정확도와 도구 준수의 차이는 어느 사건에서 발생하는가

## 원시 데이터

- 요청별 결과: `experiments/runs/tool-quality-openai-20261208.json`
- 집계: `experiments/runs/tool-score-openai-20261208.json`

## 재현 명령

```bash
python3 experiments/tools/tool_call_probe.py \
  --out experiments/runs/tool-quality-openai-20261208.json --runs 2
uv run --project experiments python experiments/tools/trajectory_score.py \
  experiments/runs/tool-quality-openai-20261208.json \
  --out experiments/runs/tool-score-openai-20261208.json
```

## 결과

| 사건 | 요청 | 정확도 | 도구 준수 | 호출 | p50 ms | p95 ms |
| --- | --- | --- | --- | --- | --- | --- |
| two-step-sum | 2 | 100% | 50% | 1 | 1723.7 | 4516.5 |
| time-then-year | 2 | 100% | 50% | 4 | 3058.4 | 3506.5 |
| three-step-arithmetic | 2 | 100% | 100% | 2 | 1922.2 | 2584.3 |
| no-tool | 2 | 100% | 50% | 1 | 805.4 | 1087.7 |
| year-mention-policy | 2 | 100% | 100% | 2 | 1758.1 | 1978.8 |
| divide-by-zero | 2 | 100% | 100% | 3 | 3084.5 | 4413.8 |
| **전체** | 12 | 100% | 75% | 13 | 1978.8 | 4516.5 |

- 전체 점수 0.9125 (정확도 0.65, 도구 준수 0.35)

## 해석

- 최종 응답 정확도는 12/12
- 도구 준수는 9/12. `two-step-sum`·`time-then-year`·`no-tool` 각 1회 실패
- `no-tool` 1회는 금지 도구 호출 또는 불필요 호출
- 호출 수 13건으로 기대 대비 미달. 일부 계산을 도구 없이 처리했을 가능성

## 한계

- 사건당 2회, 단일 모델·시점
- 합성 프롬프트·도구 3종
- 도구 호출 인자·중간 결과 미수집. 실패 원인 구분 불가
