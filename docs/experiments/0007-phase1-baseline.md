# EXP-0007: Phase 1 기준선 — 오류 메시지 지문 기반 반복 판정

- 날짜: 2026-11-28
- Phase / 작업: P1-08 (이슈 #91)
- 코드 버전: main (P1-01~P1-07 병합 후)
- 관련 문서: `docs/guides/evaluation.md`(지표·라벨·분리 정의), EXP-0006(Phase 0 보고서)

## 질문

- 기존 반복 이슈 분석 방식(오류 메시지 지문 + 과거 Incident 정확 일치 검색)의 정확도·처리 시간·비용 기준선
- 지문 방식(A1 원문, A2 정규화, A2 + 코드 위치)별 차이와 실패 유형

## 조건

| 항목 | 값 |
| --- | --- |
| 분석 대상 | 유효 실행 34회, 오류 Event 6,752건 (무효 실행 `r-20261127-805d` 제외, `evaluation/invalidated-runs.toml`) |
| 처리 순서 | 실행 시작 시각 오름차순, 실행 종료 시 진행 중 Incident 종료 (Phase 1 근사) |
| 검색 | PostgreSQL 지문 정확 일치 (A3 최하단) |
| 라벨 | 주입 시작 ~ 해제 시작 + 30초 구간 = 실행의 원인 라벨 (S01·S02 = POLICY), 그 밖 = NOISE |
| 분리 | 조건 단위: 기본 조건 = train, 파라미터 변형 = eval |
| LLM | 미사용 (R5) |

| 분리 | 조건 | 실행 | Event |
| --- | --- | --- | --- |
| train | S01 `invalid-payload` 0.5 | 3 | 66 |
| train | S02 `low-quota-workspace` 0.5 | 2 | 200 |
| train | S03 `connection-hold` 10개 | 8 | 1,970 |
| train | S06 `latency` 15,000 ms | 9 | 2,978 |
| eval | S01 0.3 · 0.7 | 2 · 2 | 37 · 159 |
| eval | S02 0.2 | 2 | 95 |
| eval | S03 8개 | 2 | 101 |
| eval | S06 12,000 · 20,000 ms | 2 · 2 | 510 · 636 |

## 결과

### 지표 (전체 34회)

| 지표 | A1 원문 | A2 정규화 | A2 + 코드 위치 |
| --- | --- | --- | --- |
| 지문 수 | 3,857 | 24 | 24 |
| Incident 수 | 3,731 | 152 | 152 |
| 반복 판정 Precision | 0.886 (TP 62 / FP 8) | 0.794 (TP 108 / FP 28) | 0.794 |
| 반복 판정 Recall | 0.019 (FN 3,272) | 0.777 (FN 31) | 0.777 |
| False Merge Rate (Incident 내) | 0.002 (9 / 3,731) | 0.184 (28 / 152) | 0.184 |
| False Merge Rate (반복 연결 묶음) | 0.1 (1 / 10) | 0.25 (4 / 16) | 0.25 |
| Coverage | 1.0 | 1.0 | 1.0 |
| 처리 시간 p50 / p95 (Event당) | 5.45 / 33.81 ms | 0.056 / 0.135 ms | 0.068 / 0.143 ms |
| LLM 토큰 | 0 | 0 | 0 |

### 분리별 (A2)

| 분리 | Precision | Recall | False Merge (Incident 내) | False Merge (묶음) |
| --- | --- | --- | --- | --- |
| train (22회) | 0.851 | 0.782 | 0.162 | 0.25 |
| eval (12회) | 0.629 | 0.759 | 0.257 | 0.444 |

### 반복 연결 내역

| 연결 (Incident 원인 → 연결 대상 원인) | A1 | A2 |
| --- | --- | --- |
| S03 → S03 | 25 | 44 |
| S06 → S06 | 37 | 64 |
| S03 → S06 | 4 | 7 |
| S06 → S03 | 4 | 7 |
| NOISE·POLICY 관련 | 0 | 14 |

### 혼합 Incident의 첫 Event 오류 코드 (A2, 28건)

| 오류 코드 | 혼합 Incident |
| --- | --- |
| `UPSTREAM_TIMEOUT` | 16 |
| `OUTCOME_UNRESOLVED` | 9 |
| 오류 코드 부재 | 3 |

## 해석

- A1: 지문에 ID·지연값이 그대로 남아 같은 장애의 Event도 대부분 새 지문 → Recall 0.019. Precision 0.886은 반복 판정 자체가 70건뿐인 결과
- A2: 지문 24개로 반복 판정 Recall 0.777까지 상승. 대신 S03·S06의 엣지 `504 UPSTREAM_TIMEOUT`이 같은 지문 → 서로 다른 원인의 반복 연결 14건(S03→S06 7, S06→S03 7). EXP-0006의 False Merge 예측과 일치
- eval 분리에서 Precision 0.629로 하락: 파라미터만 다른 조건에서도 지문이 같아 원인 구분 근거 부재. 학습 데이터 증가로 개선되지 않는 구조적 한계
- A2 + 코드 위치 = A2: 이 데이터에서 정규화 메시지마다 서비스·로거가 하나뿐. 엣지 로그의 로거(chat-api `ConversationService`)가 두 원인에 공통이라 코드 위치도 구분 근거 부재
- 처리 시간·비용: 정확 일치 검색이라 Event당 1 ms 미만(A2), LLM 비용 0. 이후 Phase 비교 시 정확도 향상 대비 시간·비용 증가분의 기준

## 실행 간 잔류 영향 (발견)

- agent-orchestrator의 결과 미확인 Run 정리(`reconcile.after` 2분 + `interval` 30초)가 실행 간 대기(Phase 0 반복 20초, P1-07 배치 10초)보다 길어, 이전 실행의 `OUTCOME_UNRESOLVED` 오류 로그가 다음 실행 구간에 기록
- 대상: 14회 실행, 이전 실행이 S03·S06이었던 경우. 시간 구간 라벨이 이 Event를 현재 실행 원인으로 라벨 → S01·S02 실행의 정책 거절 비율 하락(POLICY 549건 중 IGNORED 458건, 나머지 대부분 이 Event), 혼합 Incident 9건
- 실제 장애 운영에서도 발생 가능한 지연 증상(이전 장애의 뒤처리 오류)이지만, 정답 라벨 관점에서는 오염
- 조치: 반복 실행 스크립트 기본 대기 160초로 상향(`experiments/tools/run_batch.sh`). 기존 데이터는 재실행 없이 한계로 기록

## 한계와 위협 요인

- 라벨 = 시간 구간. 실행 간 잔류 Event와 구간 경계의 정상 오류를 원인 라벨로 오분류 가능
- Incident 종료 = 실행 종료 근사. 실제 운영의 장애 경계와 차이
- S03 eval 조건(점유 8개) 증상 0건 (엣지 오류 0건). 이 조건의 Event 101건 전부 직전 S06 실행의 `OUTCOME_UNRESOLVED` 정리 Event → S03 eval 원인 구분 평가 불가. 아래 갱신 절에서 증상 있는 변형(풀 6·16) 추가
- 실행 4회(`r-20261127-ee5a`, `1c5e`, `a410`, `4e92`)는 JSON 로그 도입(P0-11) 전 실행 → 부하 결과 Event만 수집
- 부하 결과 Event에는 오류 메시지 부재 → 상태 코드·오류 코드만 지문 근거
- 담당자 검토 시간: 검토 기록 기능만 구현, 실제 검토 0건 → 미측정
- 실행 34회, 시나리오 4종. 통계적 일반화 불가

## 갱신 (2026-11-28): 증상 있는 S03 평가 조건 추가 (P1-09, #94)

원래 결과(위 절)는 유지. 아래는 실행 4회 추가 후 같은 명령 재계산값

| 항목 | 내용 |
| --- | --- |
| 추가 실행 | S03 풀 16·점유 16: `r-20261128-a3d5`, `d4c5`. S03 풀 6·점유 6: `r-20261128-6067`, `a748` (풀 축소 실효 수정 후, PR #104) |
| 제외 | `r-20261128-ef77`, `5552`: 풀 축소 미실효(열린 커넥션 10 > 최대 6)로 조건 미성립 → `evaluation/invalidated-runs.toml` |
| 분석 대상 | 유효 실행 38회, 오류 Event 7,438건. 추가 4회의 `unparsed_log_lines` 0 (llm-provider JSON 로그, PR #102) |
| trace | a3d5·d4c5 trace 미보관 (Collector bind mount가 삭제된 worktree 경로, PR #104 가드 추가). 6067·a748 실행별 trace 보관 |

| 지표 (A2) | 전체 34회 → 38회 | eval 12회 → 16회 |
| --- | --- | --- |
| 반복 판정 Precision | 0.794 → 0.819 | 0.629 → 0.769 |
| 반복 판정 Recall | 0.777 → 0.795 | 0.759 → 0.820 |
| False Merge (Incident 내) | 0.184 → 0.152 | 0.257 → 0.134 |
| False Merge (반복 연결 묶음) | 0.25 → 0.25 | 0.444 → 0.267 |
| 서로 다른 원인 연결 (S03↔S06) | 14 → 16 | — → 8 (S03→S06 2, S06→S03 6) |

| 지표 (A1) | 전체 38회 | eval 16회 |
| --- | --- | --- |
| Precision / Recall | 0.898 / 0.021 | 0.879 / 0.026 |

- eval Precision 상승 원인: 기존 S03 eval 조건(점유 8개)은 증상 0건, Event 전부 직전 실행 정리 Event → 반복 판정 대부분 오연결. 증상 있는 S03 eval 조건 추가로 S03→S03 정답 연결 29건
- 결론 불변: A2는 S03·S06 엣지 504 공통 지문으로 서로 다른 원인 연결 발생 (전체 16건, 묶음 False Merge 0.25)
- 처리 시간 p95 재측정값(A2 0.024 ms, A1 2.54 ms)이 원래 값(0.135 ms, 33.81 ms)과 크게 다름: 같은 코드·데이터에서 측정 시점 부하 차이. Event당 처리 시간은 비교 지표로 불안정, 이후 Phase 비교 시 같은 조건 반복 측정 필요

## Phase 2 착수 근거

| 근거 | 내용 |
| --- | --- |
| 기준선 | A2 Precision 0.794 · Recall 0.777 · 묶음 False Merge 0.25 (전체), eval Precision 0.629 |
| 실패 유형 | 같은 엣지 증상의 서로 다른 원인 연결 (S03 ↔ S06) |
| 개선 방향 | trace 하위 서비스 span·지표 근거 사용 (EXP-0006 구분 근거), 검색 후보 순위 출력 (Recall@K·MRR 측정) |

## 원시 데이터

- 실행: `experiments/runs/<run_id>/`, 정답: `evaluation/ground-truth/<run_id>.json` (git 제외)
- 실행 목록: EXP-0002~0005 run_id + P1-07 배치 20회 (`r-20261127-72f1`, `1bc4`, `d379`, `7c8c`, `3598`, `1c70`, `2885`, `4b5b`, `0569`, `5d1e`, `7d9d`, `c87c`, `dd62`, `6e13`, `b0a4`, `bd26`, `078c`, `585f`, `044a`, `db00`)
- 판정·평가 결과: 아래 재현 명령의 출력 (git 제외)

## 재현 명령

```bash
make up
RUNS=$(ls evaluation/ground-truth/*.json | xargs -n1 basename | sed 's/.json$//' | grep -v r-20261127-805d)
make intel ARGS="ingest --runs-dir experiments/runs $(printf -- '--run-id %s ' $RUNS)"
for m in a1 a2 a2-location; do
  make intel ARGS="classify --method $m --reset"
  make intel ARGS="export --method $m --out /tmp/p1-all-$m.jsonl"
  for s in all train eval; do
    uv run --project evaluation python -m aiops_evaluation --judgements /tmp/p1-all-$m.jsonl \
      --ground-truth-dir evaluation/ground-truth --split $s --out /tmp/p1-eval-all-$m-$s.json
  done
done
```
