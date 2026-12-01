# EXP-0015: Phase 9 — 사람 개입 최소화 통합 평가

- 날짜: 2026-11-30
- Phase / 작업: Phase 9 (이슈 #139)
- 코드 버전: `79df44c` (`feat/phase9-integrated-eval`), Phase 7·8 결과 위
- 관련 ADR: ADR-0015. 새 기술·의존성 0건

## 질문

- 감지 → 상관 → 분류 → 조치 파이프라인 전체를 한 번에 돌릴 때 장애당 사람 개입 횟수·자동 처리율·MTTR은 얼마인가
- 자동화 이전 수동 절차(장애 인지 후 사람이 호출받고 조치 명령 실행) 대비 사람 개입이 줄어드는가
- Phase 8에서 수정한 감시자 기동 직후 과거 장애 재감지 결함이 재시험에서 나타나지 않는가

## 조건

| 항목 | 값 |
| --- | --- |
| 시험 순서 | 감시자·Worker(runbook `intelligence/runbooks/testbed.toml`)·승인 모사 기동 → 무장애 부하 75 s → S03 → 장애 사이 75 s·SSM 풀 크기 원복 → S03 → 75 s → S06 → 종료 대기 20 s |
| 장애 | S03 `db.connection-hold` 10개(풀 최대 10 전체), S06 `provider.latency` 15 s |
| 장애 단계 | baseline 20 · inject 10 · hold 150 · remove 10 · recover 20 s, 1 RPS. hold 150 s = 조치 실행·확인 시간 확보 |
| 감지 | 상시 감시자(`watch`)가 Prometheus 지표 15 s 주기 조회, 서비스별 이상 규칙(오류율·지연 p95·포화·timeout), 기준선 대비 임계값 |
| 상관 | onset ± 60 s + 서비스 겹침(trace 경로), 판단 보류 그룹은 시간만 |
| 자율도 | min(runbook 등급, 근거 상한): 근거 충분 + 반복 서명 L3, 충분 + 새 서명 L2, 부족 L1. runbook 없는 원인 L1 |
| 승인 모사 | AWAITING_APPROVAL 즉시 `remediation approve` 실행(사람 승인 1회로 집계), 지연 0 s·시간 초과 120 s |
| 수동 기준선 | 장애당 2회: 사람 인지(호출) 1 + 사람의 조치 명령 실행 1. EXP-0013 상관 전 측정(사람 호출 3회 포함) 기준 |
| 난이도 조건 | 동일 스택, 동일 시나리오·장애 단계, 차이는 자동화 여부. 수동 대응 실행은 이번 시험 범위 밖 |
| 환경 | 호스트 macOS arm64, Docker Compose 스택, Ollama 호스트(qwen2.5, 포트 11435) |
| 반복 | 장애 3건(S03 2회, S06 1회), 1회 실행 13.1분 |

### 수동 기준선 산정 근거

- 수동 대응 절차: 부하·지표 알림 → 담당자 확인 → usage-service 풀 크기 확인 → SSM 파라미터 변경 → 정상화 확인.
- 사람 개입 단위: 알림 확인(호출 수신) 1, 조치 명령 실행 1. 같은 절차를 장애마다 반복.
- 수동 복구 시간은 이 저장소에 측정 기록 0건 → 비교 대상 제외(미측정). 비교는 사람 개입 횟수만.

## 결과

| 지표 | S03 1회차 (새 서명) | S03 2회차 (반복 서명) | S06 |
| --- | --- | --- | --- |
| 실행 | `r-20261130-ea51` | `r-20261130-854b` | `r-20261130-dc1b` |
| 장애 대표 Incident (구성 결정) | 1 (11건 상관) | 1 (11건 상관) | 1 (9건 상관) |
| 원인 대표 (분류) | `usage-service POST /v1/quota-reservations timeout` | 동일 | `llm-provider POST /v1/chat/completions timeout` |
| MTTD (inject 시작 → 첫 귀속 Incident) | 29.9 s | 29.0 s | 43.4 s |
| 판정·계획 (감지 → 조치 실행) | 34.5 s | 31.0 s | 호출 53.6 s |
| 조치 | L2 승인 0.9 s → SSM 풀 10 → 20 | L3 자율 → SSM 풀 10 → 20 | L1 호출 `NO_RUNBOOK` |
| 확인 완료 (신호 정상화) | 45.3 s | 50.0 s | — |
| MTTR (inject 시작 → 확인 완료) | 109.8 s | 109.2 s | 미해당 (조치 미실행) |
| 사람 개입 (호출 + 승인) | 1 (승인) | 0 | 1 (호출) |
| 자동 처리 (개입 0 + VERIFIED) | 아니오 | 예 | 아니오 |
| 잘못된 자동 조치 | 0 | 0 | 0 |

| 통합 지표 | 값 | 산식·근거 |
| --- | --- | --- |
| 장애당 사람 개입 | 0.67회 (2/3) | 호출 1 + 승인 1 |
| 수동 기준선 장애당 사람 개입 | 2회 | 위 §수동 기준선 |
| 사람 개입 감소 | 1.33회/장애 (67%) | (2 − 0.67) / 2 |
| 자동 처리율 | 0.33 (1/3) | VERIFIED + 개입 0 |
| 잘못된 자동 조치 | 0/3 | 실행 조치 2건 모두 기대 원인 서비스, 오조치 0 |
| 고아 Incident | 0 | 어느 장애에도 귀속되지 않은 Incident 없음, 귀속되지 않은 조치 0 |
| 장애당 Incident | 1 / 1 / 1 | 같은 장애의 신호 Incident 31건 → 28건 `CORRELATE/SAME_FAULT` |
| 무장애 구간 오탐 수 | 0 | 알림 31건 전부 장애 구간(무장애 75 s × 2 + baseline 20 s) 안, 기동 전 알림 0 |
| SSM 원복 | 2건 | 두 S03 조치 후 풀 크기 20 → 10 복원 확인 |

### 구간 분해 (관측값)

| 구간 | S03 1회차 | S03 2회차 |
| --- | --- | --- |
| inject 시작 → 감지 | 29.9 s | 29.0 s |
| 감지 → 조치 실행 | 34.5 s | 31.0 s |
| 조치 실행 → 확인 완료 | 45.3 s | 50.0 s |
| 합계 | 109.8 s | 109.2 s |

## 해석

- **사람 개입**: 장애 3건 중 반복 서명 1건만 사람 개입 0으로 복구. 두 S03 모두 사람 호출 없이 자동 진행(승인은 스크립트 모사, 실제 운영에서는 사람 반응 시간 추가).
- **승인은 병목이 아님**: 승인 요청 → 승인 0.9 s(모사). MTTR에서 승인 대기는 1 s 미만이고, 대부분은 감지(29 s)와 확인(45~50 s) 구간.
- **S06 처리 경계**: 원인은 llm-provider로 정확히 분류했지만 되돌림이 가능한 운영 조치가 없어 호출로 종료. 자동 처리율 상한은 감지·분류 정확도가 아니라 runbook이 덮는 원인 범위로 결정.
- **감시자 결함 수정 확인**: 시험 시작 00:16:44 UTC, 첫 알림 onset 00:18:30 UTC. 기동 이전 이력(전일 시험)에서 발생한 알림·Incident 0건 → EXP-0014 시험 3의 기동 직후 재감지 결함은 재현 0건.
- **상관**: 신호 Incident 31건 → 장애 3건 통합(28건 SAME_FAULT). 장애 대표는 포화 신호 지지 원인(usage-service)으로 유지.

### Phase 7·8·9 통합 (같은 시나리오, 측정 4회)

| 실행 | 장애 | 자율도 | MTTD | MTTR | 사람 개입 |
| --- | --- | --- | --- | --- | --- |
| EXP-0014 시험 2 | S03 새 서명 | L2 | 29.4 s | 155.2 s | 1 |
| EXP-0014 시험 2 | S03 반복 서명 | L3 | 26.7 s | 92.0 s | 0 |
| EXP-0015 | S03 새 서명 | L2 | 29.9 s | 109.8 s | 1 |
| EXP-0015 | S03 반복 서명 | L3 | 29.0 s | 109.2 s | 0 |

- MTTD 26.7 ~ 29.9 s, MTTR 92.0 ~ 155.2 s. MTTR 분산은 판정·계획 대기와 신호 정상화 확인 구간 차이(가정: 근거 도착 시각·부하 대기열).
- 같은 원인의 두 번째 장애는 4회 중 2회 L3(개입 0), 첫 장애는 L2(승인 1). 반복 원인 학습이 사람 개입을 줄이는 지점.

## 한계와 위협 요인

- 장애 3건 1회 실행. MTTD·MTTR의 실행 간 차이는 원인별 미분해.
- 승인 모사 즉시 처리 → 실제 운영 MTTR에는 사람 반응 시간이 추가.
- MTTR은 신호 정상화(확인 조건) 기준이며 사용자 체감 복구 완료 시점과 불일치.
- 수동 복구 시간은 측정 기록이 없어 비교 불가. 사람 개입 횟수만 수동 기준선과 비교.
- S03 조치(풀 크기 상향)는 증상 완화이며 점유 커넥션은 잔존. 상향 값 20은 초기값.
- 같은 실행에서 S06이 S03와 시간상 겹치지 않아야 하나, 공통 진입 서비스(chat-api) 지연 알림이 두 장애에 모두 나타남 → 상관 window 확장 시 병합 위험.
- Ollama 대기열·호스트 다른 컨테이너 부하가 확인 구간에 영향 가능.

## 원시 데이터

- 결과: `experiments/runs/p9/p9.json` (git 제외), 로그 `experiments/runs/p9/p9-logs/{watch,work,load,approvals}.log`, 호출 `pages.jsonl`, 내보내기 `export.json`(알림 31·Incident 31·분류 결정 31)·`remediation.json`, 시나리오 사본 `scenario-{1,2,3}.toml`, 실험기 출력 `fault-{1,2,3}.log`
- 실행: S03 `r-20261130-ea51`, S03 `r-20261130-854b`, S06 `r-20261130-dc1b` + 정답 `evaluation/ground-truth/<run_id>.json` (평가기 측만 읽음, git 제외)
- DB 스키마: `p9`

## 재현 명령

```bash
# 선행: make up, make llm-up, intelligence-db(localhost:5433). Collector 출력 = 주 작업 사본 경로
uv run --project intelligence python experiments/tools/remediation_trial.py --name p9 \
    --scenario evaluation/scenarios/S03-db-connection-pool-exhaustion.toml \
    --scenario evaluation/scenarios/S03-db-connection-pool-exhaustion.toml \
    --scenario evaluation/scenarios/S06-provider-latency.toml \
    --traces-dir infra/otel/output --out experiments/runs/p9/p9.json
```
