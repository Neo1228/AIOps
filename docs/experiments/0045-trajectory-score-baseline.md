# EXP-0045: 도구 궤적 통합 채점 기준선

- 날짜: 2026-12-08
- Phase / 작업: Phase 16 이후 역량 보강 (ADR-0028)
- 도구: `experiments/tools/trajectory_score.py`
- 원시 입력: `experiments/runs/tool-quality-*.json` 11개

## 질문

- 기존 도구 품질 산출물을 하나의 점수로 비교할 수 있는가
- 정확도·도구 준수·중복 호출·지연 중 다음 개선 우선순위는 무엇인가

## 방법

```bash
uv run --project experiments python experiments/tools/trajectory_score.py \
  experiments/runs/tool-quality-*.json --out experiments/runs/tool-score.json
```

- 점수: 정확도 0.6 + 도구 준수 0.3 + 효율 0.1
- 효율: `1 - 중복 호출 / 전체 도구 호출` (하한 0)
- 중복 호출: 한 요청에서 같은 도구 이름의 호출 횟수가 `max(1, 기대 횟수)`를 초과한 부분
- 지연: `latency_ms`의 p50·p95 (nearest-rank)

## 원시 데이터

- 입력: `experiments/runs/tool-quality-*.json` 11개
- 집계 출력: `experiments/runs/tool-score.json`

## 재현 명령

```bash
uv run --project experiments python experiments/tools/trajectory_score.py \
  experiments/runs/tool-quality-*.json --out experiments/runs/tool-score.json
```

## 결과

| 사건 | 요청 | 정확도 | 도구 준수 | 중복 호출 | 호출 | p50 ms | p95 ms |
| --- | --- | --- | --- | --- | --- | --- | --- |
| two-step-sum | 27 | 92.6% | 74.1% | 16 | 36 | 2484.4 | 4784.4 |
| time-then-year | 27 | 92.6% | 70.4% | 18 | 61 | 3074.4 | 4105.9 |
| three-step-arithmetic | 27 | 92.6% | 96.3% | 17 | 50 | 2223.5 | 2863.5 |
| no-tool | 27 | 88.9% | 92.6% | 1 | 13 | 890.7 | 2883.3 |
| divide-by-zero | 27 | 100.0% | 81.5% | 9 | 33 | 2201.8 | 3281.3 |
| year-mention-policy | 6 | 100.0% | 100.0% | 0 | 4 | 1969.9 | 2553.9 |
| **전체** | 141 | 93.6% | 83.7% | 61 | 197 | 2239.1 | 3731.5 |

- 전체 점수 0.8818, 효율 0.6904
- 도구 준수는 83.7%로 정확도(93.6%)보다 미달
- 호출 197건 중 중복 61건(31.0%)이 효율 점수 0.6904로 하락

## 해석

- 정확도는 이미 93.6%이나, 같은 도구를 반복 호출 경향 잔존
- `time-then-year`는 호출 61건으로 가장 많고 도구 준수 70.4%로 최저
- 다음 개선 우선순위: 중복 호출 억제, 도구 선택 안내, 지연 p95 3.7초 구간

## 한계

- 서로 다른 시점·조건의 `tool-quality` 파일 합산. 동일 대화의 중복 집계 가능성
- 중복 호출은 인자 비교 없이 도구 이름 반복으로 근사. 정당한 반복 호출의 중복 계산 가능성
- 기대 도구 횟수가 없는 산출물은 `max(1, 기대)` 규칙으로 처리.
- 모델·프롬프트·도구 목록이 파일마다 다를 수 있어 전체 점수를 단일 성능 지표 해석 금지.

## 후속

- 중복 호출 억제 전후를 같은 입력으로 비교.
- 궤적 채점기를 정기 평가에 연결하고 사건별 기준선 고정.
