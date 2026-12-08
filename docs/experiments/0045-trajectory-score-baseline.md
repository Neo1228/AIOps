# EXP-0045: 도구 궤적 통합 채점 기준선

- 날짜: 2026-12-08
- Phase / 작업: Phase 16 이후 역량 보강 (ADR-0028)
- 도구: `experiments/tools/trajectory_score.py`
- 원시 입력: `experiments/runs/tool-quality-*.json` 11개

## 질문

- 기존 도구 품질 산출물의 단일 점수 비교 가능성
- 정확도·도구 준수·지연 중 다음 개선 우선순위

## 방법

- 정확도: `check_ok`가 true인 요청 비율
- 도구 준수: `tools_ok`가 true인 요청 비율
- 지연: `latency_ms`의 p50·p95 (nearest-rank)
- 호출 수: 요청별 `tool_calls` 길이의 합 (성능 비교용)

## 원시 데이터

- 입력: `experiments/runs/tool-quality-*.json` 11개
- 집계 출력: `experiments/runs/tool-score.json`

## 재현 명령

```bash
uv run --project experiments python experiments/tools/trajectory_score.py \
  experiments/runs/tool-quality-*.json --out experiments/runs/tool-score.json
```

## 결과

| 사건 | 요청 | 정확도 | 호출 | p50 ms | p95 ms |
| --- | --- | --- | --- | --- | --- |
| two-step-sum | 27 | 92.6% | 36 | 2484.4 | 4784.4 |
| time-then-year | 27 | 92.6% | 61 | 3074.4 | 4105.9 |
| three-step-arithmetic | 27 | 92.6% | 50 | 2223.5 | 2863.5 |
| no-tool | 27 | 88.9% | 13 | 890.7 | 2883.3 |
| divide-by-zero | 27 | 100.0% | 33 | 2201.8 | 3281.3 |
| year-mention-policy | 6 | 100.0% | 4 | 1969.9 | 2553.9 |
| **전체** | 141 | 93.6% | 197 | 2239.1 | 3731.5 |

- 정확도·지연·호출 수만 유효
- 도구 준수·전체 점수: **미산출** (아래 측정 정정)

## 측정 정정

- 초안의 도구 준수 83.7%, 점수 0.9014는 무효
- `time-then-year` 기대 도구의 `current_time` 단일 기록. 실제 절차는 `current_time`·`calculator` 두 도구 필요
- 일부 원시 파일은 `forbidden_tools` 판정 이전 생성. `no-tool` 사건의 금지 도구 위반이 준수 실패로 미집계
- 기대·금지 도구가 다른 산출물의 준수 합산 시 기준선 과대
- `tools_ok` 판정의 순수 함수 분리, `time-then-year` 기대 도구 두 개로 수정 (`experiments/tools/tool_call_probe.py`)
- 다음 실행부터 새 판정 사용. 기존 파일 미수정

## 해석

- 정확도 93.6%는 유효하며, 사건별 차이는 88.9~100.0%
- p95 최고는 `two-step-sum` 4784.4 ms, 최저는 `year-mention-policy` 2553.9 ms
- 도구 준수 우선순위는 재측정 후 결정. 현재 수치로 도구 안내 효과 주장 금지

## 한계

- 서로 다른 시점·조건 산출물의 합산. 동일 대화 중복 집계 가능성
- 파일별 모델·프롬프트·도구 목록 차이. 전체 지표의 단일 성능 해석 금지
- 기존 원시 파일은 `expected_calls`가 없어 과다 호출·정당한 반복 호출 구분 불가. 수정 프로브는 `expected_calls` 기록

## 후속

- OpenAI 키 확보 후 수정된 프로브로 2회 이상 재실행, 도구 준수 기준선 고정
- 프로브 산출물의 `expected_calls`로 과다 호출 측정. 도구 인자 기록은 후속
- 도구 선택 안내 전후의 동일 입력 비교
