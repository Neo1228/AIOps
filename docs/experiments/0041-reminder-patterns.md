# EXP-0041: 리마인더 패턴 확장 — 한국어 연산·시간 질의

- 날짜: 2026-12-08
- 관련: ADR-0024, EXP-0040
- 도구: `experiments/tools/tool_call_probe.py`

## 질문

- 한국어 연산 표현(“곱하기” 등)과 시간 질의에도 리마인더가 동작하는가
- 연도 언급 같은 비시간 질의에 오탐이 없는가

## 변경

| 영역 | 내용 |
| --- | --- |
| 산술 패턴 | 숫자·연산자 외 `곱하기·더하기·빼기·나누기·곱·더·빼·나누` 허용 |
| 시간 패턴 | `현재 시각`, `지금 시간`, `오늘 날짜`, `current time/date` → current_time 리마인더 |
| 오탐 방지 | 연도만 언급한 정책 질의는 리마인더 미적용 |
| 도구 | 질의별 새 대화, `forbidden_tools` 검사 추가 |

## 결과

| 항목 | 값 |
| --- | --- |
| 요청 | 6종 × 3회 = 18건 |
| 응답 정확 | 18/18 |
| 기대·금지 도구 준수 | 16/18 |
| 지연 p50 | 2,082ms |

| 질의 | 준수 |
| --- | --- |
| 한국어 two-step 산술 | 3/3 |
| 시간 질의(current_time) | 3/3 |
| three-step 산술 | 3/3 |
| no-tool(파리) | 2/3 |
| 연도 언급 정책(오탐 검사) | 3/3 (calculator·current_time 0) |
| divide-by-zero | 2/3 |

- no-tool 1건은 calculator 호출(불필요 도구).
- divide-by-zero 1건은 calculator 대신 knowledge_search 호출.
- 연도 언급 정책 질의는 3/3 모두 리마인더 오탐 없이 통과.

## 해석

- 한국어 연산·시간 질의 리마인더 동작. two-step 한국어 3/3, 시간 3/3.
- 오탐 방지 패턴 유효. “2026년 정책” 질의에 calculator·current_time 호출 0건.
- 남은 실패는 모델의 도구 선택 변동(불필요 calculator, 잘못된 knowledge_search). 리마인더는 “필수 도구 누락”만 다루고 “잘못된 도구 선택”은 범위 밖.

## 한계와 위협 요인

- 18건 표본. 모델 변동.
- divide-by-zero는 리마인더 대상 미해당(산술 기호 0건).
- 시간 질의 연도 계산은 current_time만 요구하고 calculator 요구 0건.
- forbidden 검사는 도구 이름 기준이며, 같은 도구의 불필요 호출 미탐.

## 원시 데이터

- `experiments/runs/tool-quality-reminder3.json`
- 이전: `tool-quality-reminder2.json` (패턴 확장 전), `tool-quality-reminder.json` (공유 대화, 폐기)

## 재현 명령

```bash
make up && make llm-up && make exp-preflight
# LLM_PROVIDER_FALLBACKS= 후 llm-provider 재기동
python3 experiments/tools/tool_call_probe.py --runs 3 \
  --out experiments/runs/tool-quality-reminder3.json
```
