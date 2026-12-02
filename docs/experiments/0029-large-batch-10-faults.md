# EXP-0029: 대규모 통합 배치 — 10장애에서 자동 조치·호출 정밀도

- 날짜: 2026-12-02
- Phase / 작업: Phase 16 (이슈 #169)
- 코드 버전: `main` (ADR-0019 하이브리드 검색 포함)
- 관련 ADR: ADR-0015·0019

## 질문

- 장애 유형 5종을 2회씩 연속 실행했을 때 자동 조치율·사람 개입·MTTR·오조치가 유지되는가
- 정상 업무 조건(S01·S02)에서 불필요 호출이 0건인가
- 운영 조치가 없는 원인(S06)에서 호출이 유지되는가

## 조건

| 항목 | 값 |
| --- | --- |
| 순서 | S10→S03→S06→S01→S02→S10→S03→S06→S01→S02 (10장애) |
| 장애 단계 | baseline 20 · inject 10 · hold 150 · remove 10 · recover 20 s, 1 RPS |
| 장애 사이 | 잠잠 90 s, 무장애 60 s, 대기 상한 150 s |
| runbook | 사전 승인(복원·상향, rollback 필수·서비스 범위). S06 runbook 0건 |
| 사전 점검 | `make exp-preflight` 전 항목 PASS, 모델 예열 3회, 절전 방지 |
| 실행 시간 | 48분(02:26:27~03:14:09 UTC), 종료 코드 0 |

## 결과

| # | 장애 | 실행 | 자율도·조치 | MTTD | MTTR | 사람 개입 |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | S10 | `r-20261202-2a1d` | L3 복원 2→10 VERIFIED | 45.8 s | 156.9 s | 0 |
| 2 | S03 | `r-20261202-75d0` | L3 상향 10→20 VERIFIED | 36.4 s | 121.9 s | 0 |
| 3 | S06 | `r-20261202-eda6` | L1 호출(NO_RUNBOOK) | 43.3 s | — | 1 |
| 4 | S01 | `r-20261202-0367` | Incident 0 | — | — | 0 |
| 5 | S02 | `r-20261202-7150` | Incident 0 | — | — | 0 |
| 6 | S10 | `r-20261202-3ca5` | L3 복원 VERIFIED | 40.4 s | 124.6 s | 0 |
| 7 | S03 | `r-20261202-7ceb` | L3 상향 VERIFIED | 34.7 s | 114.9 s | 0 |
| 8 | S06 | `r-20261202-cdce` | L1 호출 | 44.3 s | — | 1 |
| 9 | S01 | `r-20261202-20ae` | Incident 0 | — | — | 0 |
| 10 | S02 | `r-20261202-d7e6` | Incident 0 | — | — | 0 |

| 집계 | 값 |
| --- | --- |
| 장애당 Incident | 1,1,1,0,0,1,1,1,0,0 |
| MTTD (6건) | 최소 34.7 / 중앙 41.8 / 최대 45.8 s |
| MTTR (4건) | 114.9·121.9·124.6·156.9, 중앙 123.2 s |
| 사람 개입 | 2 (S06 호출 2) / 전체 10 = 0.20 |
| 조치 대상 장애 | 6 (S10·S03·S06), 그중 자동 확인 4 / 6 = 0.67 |
| 정상 업무 조건(S01·S02 4건) | Incident·호출 0 |
| 잘못된 자동 조치 | 0 |
| 귀속되지 않은 Incident·조치 | 0 |
| SSM 원복 | 2건(풀 20→10, 02:36:51·03:00:06), 조치 후 hold 비활성 확인 |

## 해석

- **자율 조치 유지**: S10·S03 4건 모두 사람 개입 0으로 조치·확인. 첫 S10은 이력 0건이지만 사전 승인 runbook으로 L3.
- **호출 정밀도**: S01·S02 4건 모두 Incident 0. 정상 업무 조건에서 불필요 호출 0.
- **조치 불가 원인**: S06 2건 모두 llm-provider로 분류, runbook 없음 → 호출. 의도된 경계.
- **오조치 0·귀속 0**: 10장애 연속에서 원인 대표가 다른 장애로 유출 미발생. 장애 사이 잠잠 조건(90 s) 유지.
- **규모 효과**: 10장애에서도 장애당 사람 개입 0.20(전체), 조치 대상 기준 0.33. 이전 4장애 시험(0.67~0.75)보다 낮아 안정적.

## 한계와 위협 요인

- 10장애 1회 실행, 장애 유형 5종 2회씩. 통계적 경향 수준.
- S03 첫 실행은 S10 이력으로 반복 서명이 되어 L3. 완전히 새로운 환경의 첫 S03(L2) 경로는 이번에 미포함.
- S06 MTTR은 조치가 없어 미산정. 사용자 체감 복구 시점과 상이.
- 승인 모사 0건(사전 승인 경로만). 승인 대기 경로의 사람 반응 시간 미포함.
- 시험 중 호스트·Ollama 부하 변동 요인 미통제.

## 원시 데이터

- `experiments/runs/p17/p17.json`, 로그 `p17-logs/{watch,work,load,approvals}.log`, 내보내기 `export.json`·`remediation.json`, 시나리오 사본 `scenario-{1..10}.toml`
- 실행: 위 표 run_id + 정답 `evaluation/ground-truth/<run_id>.json` (평가기 측만)
- DB 스키마: `p8_p17`

## 재현 명령

```bash
make up && make llm-up && make exp-preflight
caffeinate -dimsu uv run --project intelligence python experiments/tools/remediation_trial.py --name p17 \
  --scenario evaluation/scenarios/S10-config-change.toml \
  --scenario evaluation/scenarios/S03-db-connection-pool-exhaustion.toml \
  --scenario evaluation/scenarios/S06-provider-latency.toml \
  --scenario evaluation/scenarios/S01-invalid-input-30pct.toml \
  --scenario evaluation/scenarios/S02-quota-exceeded.toml \
  --scenario evaluation/scenarios/S10-config-change.toml \
  --scenario evaluation/scenarios/S03-db-connection-pool-exhaustion.toml \
  --scenario evaluation/scenarios/S06-provider-latency.toml \
  --scenario evaluation/scenarios/S01-invalid-input-30pct.toml \
  --scenario evaluation/scenarios/S02-quota-exceeded.toml \
  --quiet-seconds 90 --gap-seconds 60 \
  --traces-dir infra/otel/output --out experiments/runs/p17/p17.json
```
