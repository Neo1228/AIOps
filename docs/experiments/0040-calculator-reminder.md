# EXP-0040: calculator 리마인더와 도구 준수

- 날짜: 2026-12-08
- 관련: ADR-0024, EXP-0039
- 도구: `experiments/tools/tool_call_probe.py`

## 질문

- 시스템 프롬프트 강화만으로 산술 도구 준수가 개선되는가
- 산술 답변에 calculator 미호출 시 1회 리마인더가 준수를 높이는가

## 변경

| 단계 | 내용 |
| --- | --- |
| 프롬프트 | V6 마이그레이션: “Always call calculator for any arithmetic, never compute mentally” |
| 리마인더 | 산술 패턴 + calculator 미호출 + 최종 답변이면 시스템 리마인더 1회 후 재호출 |
| 측정 도구 | 질의마다 새 대화 생성(문맥 오염 제거) |

## 결과

| 조건 | 응답 정확 | 기대 도구 포함 | p50 |
| --- | --- | --- | --- |
| 프롬프트 강화만(1차, 공유 대화) | 15/15 | 11/15 | 2,015ms |
| 프롬프트+리마인더(최종) | 15/15 | 13/15 | 2,115ms |

| 질의 | 도구 준수(최종 3회) |
| --- | --- |
| two-step-sum | 3/3 |
| time-then-year | 2/3 |
| three-step-arithmetic | 3/3 |
| no-tool | 3/3 (도구 0) |
| divide-by-zero | 2/3 |

- 남은 미준수: 시간 질의 연도 암산 1건, 5/0 도구 미호출 1건(정답).
- 1차 측정은 하나의 대화에 질의를 누적해 문맥 오염 존재. 질의별 새 대화로 재측정한 최종값만 사용.

## 해석

- 프롬프트만으로는 two-step 산술 도구 준수가 1/3 기록.
- 리마인더 적용 후 two-step 3/3, 전체 기대 도구 13/15로 개선. 응답 정확도 유지.
- 지연은 리마인더 없는 조건과 같은 범위(2.0~2.1초)다.

## 한계와 위협 요인

- 15건 표본. 모델·프롬프트 변동.
- 정규식이 “곱하기” 같은 표현 미탐.
- 시간 연도 계산은 리마인더 대상 미해당.
- 암산 정답 대비 도구 강제의 비용 편익 미측정.

## 원시 데이터

- `experiments/runs/tool-quality-reminder2.json` (최종, 질의별 새 대화)
- `experiments/runs/tool-quality-reminder.json` (공유 대화, 폐기)
- `experiments/runs/tool-quality-adherence.json` (프롬프트만, 공유 대화, 참고)

## 재현 명령

```bash
make up && make llm-up && make exp-preflight
# LLM_PROVIDER_FALLBACKS= 후 llm-provider 재기동
python3 experiments/tools/tool_call_probe.py --runs 3 \
  --out experiments/runs/tool-quality-reminder2.json
```
