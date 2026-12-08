# EXP-0052: 도구 선택 정책 전후

- 날짜: 2026-12-08
- Phase / 작업: OpenAI 도구 준수 개선
- 모델: `aiops-chat-small` → `gpt-4o-mini`
- 프로브: `experiments/tools/tool_call_probe.py`, 사건 6 × 2회

## 질문

- 산술·시간 의도가 없는 입력의 계산기·시간 도구 호출을 차단하면 도구 준수가 개선되는가
- 영어 산술 표현을 휴리스틱에 추가하면 계산기 누락이 줄어드는가

## 원시 데이터

- 이전: `experiments/runs/tool-quality-openai-20261208.json`
- 이후: `experiments/runs/tool-quality-openai-policy-20261208.json`
- 집계: `experiments/runs/tool-score-openai-policy-20261208.json`

## 재현 명령

```bash
python3 experiments/tools/tool_call_probe.py \
  --out experiments/runs/tool-quality-openai-policy-20261208.json --runs 2
uv run --project experiments python experiments/tools/trajectory_score.py \
  experiments/runs/tool-quality-openai-policy-20261208.json \
  --out experiments/runs/tool-score-openai-policy-20261208.json
```

## 결과

| 지표 | 이전 | 이후 |
| --- | --- | --- |
| 정확도 | 100% | 100% |
| 도구 준수 | 75% (9/12) | 100% (12/12) |
| 호출 | 13 | 12 |
| p50 | 1978.8 ms | 2336.3 ms |
| p95 | 4516.5 ms | 3853.2 ms |

| 사건 | 이전 준수 | 이후 준수 |
| --- | --- | --- |
| two-step-sum | 50% | 100% |
| time-then-year | 50% | 100% |
| no-tool | 50% | 100% |
| three-step-arithmetic | 100% | 100% |
| year-mention-policy | 100% | 100% |
| divide-by-zero | 100% | 100% |

## 해석

- 산술·시간 의도 없는 계산기·시간 도구 호출 차단으로 `no-tool` 준수 50% → 100%
- 영어 `times` 패턴 추가로 계산기 누락 2건 해소
- p50은 357.5 ms 증가, p95는 663.3 ms 감소

## 한계

- 사건당 2회, 단일 모델·시점
- 정책이 정당한 도구 사용을 거부할 가능성
- 도구 인자·중간 결과 미수집
