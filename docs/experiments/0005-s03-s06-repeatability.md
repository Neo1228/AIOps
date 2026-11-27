# EXP-0005: S03·S06 반복성과 회복

- 날짜: 2026-11-27
- Phase / 작업: P0-17 (이슈 #13)
- 코드 버전: main `19334f8` 이후 (P0-11 관측, P0-15 커넥션 점유 포함)
- 관련 실험: EXP-0003 (S03 1회), EXP-0004 (S06 5회와 trace 근거)

## 질문

- 같은 조건에서 S03·S06 증상이 매번 같은지 (반복성)
- 주입 해제 후 성공률과 지연이 baseline 범위로 돌아오는지, 회복 시간 편차는 얼마인지

## 조건

| 항목 | 값 |
| --- | --- |
| 시나리오 | S03 (`db.connection-hold`, 커넥션 10개), S06 (`provider.latency` 15,000 ms) |
| 부하 | 1 RPS, 시드 42, 관측 창 10초 |
| 단계 | 단계당 30초 (baseline, inject, hold, remove, recover) |
| 반복 | 시나리오별 5회, S06 5회 후 S03 5회, 실행 사이 20초 대기 |
| 회복 기준 | 해제 시작부터 연속 5건 성공 + 지연 ≤ baseline p95 × 1.5 (`aiops_experiments.analysis`) |
| 환경 | Apple M3 Pro, Docker Desktop, Compose 전체(관측 포함), 호스트 Ollama |

## 결과

### S03 (5회)

| run_id | baseline 성공률 / p95 | 주입 성공률 / p50 | 유지 성공률 / p50 | 해제 구간 p95 | 회복(초) |
| --- | --- | --- | --- | --- | --- |
| r-20261127-e816 | 1.0 / 956.7 ms | 0.033 / 2,066.8 ms | 0.033 / 2,074.9 ms | 5,245.9 ms | 11.0 |
| r-20261127-0932 | 1.0 / 863.5 ms | 0.0 / 2,047.5 ms | 0.033 / 2,062.3 ms | 3,573.4 ms | 9.0 |
| r-20261127-e5e7 | 1.0 / 730.4 ms | 0.0 / 2,060.6 ms | 0.033 / 2,044.6 ms | 4,745.1 ms | 11.0 |
| r-20261127-969b | 1.0 / 753.2 ms | 0.0 / 2,058.4 ms | 0.033 / 2,051.6 ms | 3,133.9 ms | 9.0 |
| r-20261127-ea1f | 1.0 / 675.4 ms | 0.0 / 2,063.6 ms | 0.033 / 2,046.5 ms | 5,479.4 ms | 12.0 |

- 주입·유지 구간 엣지: 504 `UPSTREAM_TIMEOUT` 292건, 201 6건 (점유 직전 커넥션을 얻은 요청)
- 회복: 최소 9.0초, 중앙값 11.0초, 최대 12.0초 (5회 모두 회복)

### S06 (5회, EXP-0004)

| 항목 | 값 |
| --- | --- |
| 주입·유지 구간 엣지 | 504 `UPSTREAM_TIMEOUT` 300건 / 300건 |
| 주입·유지 p50 | 10,130.5~10,242.9 ms |
| 해제 구간 성공률 | 0.733~0.933 |
| 회복 | 최소 31.0초, 중앙값 32.0초, 최대 36.0초 (5회 모두 회복) |

### 정리 확인

10회 모두 `cleanup_verified=True`. S03은 실행 종료 후 `GET /admin/faults/db-connection-hold` `active:false`, S06은 llm-provider `GET /admin/faults` `active:false`.

## 해석

- 반복성: 두 시나리오 모두 5회 전부 같은 엣지 증상(504 `UPSTREAM_TIMEOUT`). 주입 구간 지연 p50 범위(최대 − 최소)는 S03 19.3 ms, S06 112.4 ms
- 회복: 주입 해제 후 10회 모두 baseline 범위 복귀. S06(31~36초)이 S03(9~12초)의 약 3배
- S03 회복 지연 원인: 해제 순간 대기하던 요청(최대 35개)이 한꺼번에 커넥션을 얻어 처리 → 해제 구간 p95 3.1~5.5초
- S06 회복 지연 원인(추정): 해제 전 llm-provider가 받은 지연 요청이 15초 대기 후 Ollama로 전달되어 대기열 형성. 해제 구간 504의 trace 원인이 전부 llm-provider 쪽 (EXP-0004)
- 회복 시간 차이도 원인 구분 근거 후보. 단, 부하·timeout 설정에 따라 달라지므로 단독 근거로는 부족

## 한계와 위협 요인

- 반복 5회, 단일 호스트. 실행 순서 고정(S06 5회 → S03 5회), 순서 효과 미분리
- S06 3회차(r-20261127-bebe)는 같은 호스트의 빌드·테스트 실행과 시간 중첩 (EXP-0004)
- 1 RPS 저부하 조건. 부하 증가 시 스레드 고갈(S08)과 겹치는 영역 미측정
- 같은 호스트에서 외부 Docker 스택 동시 실행, 자원 경합 영향 미측정

## 원시 데이터

- S03: `experiments/runs/r-20261127-e816/`, `r-20261127-0932/`, `r-20261127-e5e7/`, `r-20261127-969b/`, `r-20261127-ea1f/`
- S06: `experiments/runs/r-20261127-568c/`, `r-20261127-9269/`, `r-20261127-bebe/`, `r-20261127-c360/`, `r-20261127-85f6/`
- trace: `infra/otel/output/traces.jsonl` (git 제외)
- 정답: `evaluation/ground-truth/<run_id>.json`

## 재현 명령

```bash
make up
make llm-up
for i in 1 2 3 4 5; do make exp-run SCENARIO=evaluation/scenarios/S06-provider-latency.toml PHASE_SECONDS=30 RPS=1; sleep 20; done
for i in 1 2 3 4 5; do make exp-run SCENARIO=evaluation/scenarios/S03-db-connection-pool-exhaustion.toml PHASE_SECONDS=30 RPS=1; sleep 20; done
make exp-summary RUNS="<run_id …>" TRACES=infra/otel/output/traces.jsonl
make llm-down
```
