# EXP-0042: 산술 입력 도구 선택 강제

- 날짜: 2026-12-08
- 관련: ADR-0025, EXP-0041
- 도구: `experiments/tools/tool_call_probe.py`

## 질문

- 산술 입력에서 calculator 외 도구 선택을 사전에 차단하면 준수율이 오르는가
- 도구 설명 강화가 선택 오류를 줄이는가

## 변경

| 영역 | 내용 |
| --- | --- |
| 사가 | 산술 패턴 + calculator 허용 + 다른 도구 호출 → 실행 전 거부(`TOOL_SELECTION_REJECTED`) |
| 계약 | `TOOL_SELECTION_REJECTED` 오류 코드 추가 |
| 설명 | calculator “모든 산술, knowledge_search 금지”, knowledge_search “산술 금지” |
| 패턴 | `5를 0으로 나누는` 같은 한국어 나눗셈 표현 추가 |

## 결과

| 항목 | 값 |
| --- | --- |
| 응답 정확 | 18/18 |
| 기대·금지 도구 준수 | 15/18 |
| p50 | 2,803ms |

| 질의 | 준수 |
| --- | --- |
| 한국어 two-step 산술 | 2/3 |
| 시간 질의(current_time) | 2/3 |
| three-step 산술 | 3/3 |
| no-tool(파리) | 2/3 |
| 연도 언급 정책(오탐 검사) | 3/3 |
| divide-by-zero | 3/3 (이전 2/3) |

- divide-by-zero에서 knowledge_search 호출이 차단되고 calculator로 재선택.
- two-step 1건은 리마인더 후에도 도구 없이 완료, time 1건은 current_time 없이 calculator만 호출, no-tool 1건은 불필요 calculator 호출.
- 연도 언급 정책 질의는 금지 도구 0건으로 오탐 0건.

## 해석

- 잘못된 도구 **실행**은 차단(divide 3/3). 모델은 오류 결과를 받고 재선택.
- 도구 **누락**은 리마인더 1회로 교정되지 않는 사례 잔존.
- 불필요 도구 호출(비산술 calculator)은 이번 범위 밖.
- 지연 p50은 2.8초로 이전 2.1초 대비 높은 편. 표본 18건·모델 변동으로 우열 미판정.

## 한계와 위협 요인

- 18건 표본.
- 산술 패턴이 자연어 표현을 모두 미포함.
- 리마인더 1회 제한. 재선택 실패 시 추가 교정 0건.
- 불필요 호출은 금지 도구 목록으로만 검사.

## 원시 데이터

- `experiments/runs/tool-quality-selection.json`
- 이전: `tool-quality-reminder3.json`, `tool-quality-reminder2.json`

## 재현 명령

```bash
make up && make llm-up && make exp-preflight
# LLM_PROVIDER_FALLBACKS= 후 llm-provider 재기동
python3 experiments/tools/tool_call_probe.py --runs 3 \
  --out experiments/runs/tool-quality-selection.json
```
