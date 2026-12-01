# EXP-0020: Phase 14 — 사전 승인 runbook의 자율 조치

- 날짜: 2026-12-01
- Phase / 작업: Phase 14 (이슈 #149)
- 코드 버전: 시험 `feat/phase14-preapproved` (P14-01·02 적용 전 실행, 최종 정책과 같은 경로)
- 관련 ADR: ADR-0015. 새 기술·의존성 0건

## 질문

- 되돌림 가능·서비스 범위 조치를 운영자가 사전 승인하면 신규 원인도 승인 없이 실행되는가
- 사전 승인이 최근 실행 실패·정의 변경 가드를 우회하지 않는가

## 조건

| 항목 | 값 |
| --- | --- |
| 시험 순서 | 감시자·Worker 기동 → 무장애 75 s → S03 → 장애 사이 90 s 잠잠·60 s 무장애 → S03 |
| 장애 | S03 `db.connection-hold` 10개(풀 최대 10 전체) |
| 장애 단계 | baseline 20 · inject 10 · hold 150 · remove 10 · recover 20 s, 1 RPS |
| 사전 승인 | `raise-db-pool-size`·`restore-db-pool-size`: `requires_approval = false`, 되돌림 단계(ssm-restore) 존재, 서비스 범위 |
| 자율도 | 등급 = min(runbook 상한, 근거 상한). 충분 + 사전 승인 + 되돌림 가능 + 서비스 범위 + (이력 0건 또는 최근 VERIFIED) = L3, 최근 실행 실패 = L2, 근거 부족 = L1 |
| 가드 | 최근 실행 (상태, 정의 지문) 조회. 정의 변경·검증 실패 시 L2 회귀. `reversible = true`면 `rollback` 필수(기동 시 검증) |
| 승인 모사 | 사용 0건(승인 요청 0건 검증 목적) |
| 사전 예열 | llm-provider 소형 모델 요청 3회(첫 1.7 s, 이후 0.1 s) |
| 환경 | 호스트 macOS arm64, Docker Compose, Ollama(qwen2.5, 11435), 절전 방지 |
| 반복 | 장애 2건 1회, 11.8분 |

## 결과

| 지표 | S03 1회차 (신규) | S03 2회차 (반복) |
| --- | --- | --- |
| 실행 | `r-20261201-ba6b` | `r-20261201-ce1d` |
| 분류 근거 | 신규·충분 | 반복·충분 |
| 자율도 | L3 (승인 요청 0건) | L3 (승인 요청 0건) |
| 조치 | 풀 10 → 20 | 풀 10 → 20 |
| MTTD | 32.8 s | 28.1 s |
| 조치 실행 (시작 기준) | 96.4 s | 59.9 s |
| MTTR | 133.6 s | 113.8 s |
| 사람 개입 (호출 + 승인) | 0 | 0 |
| 장애 대표 Incident | 1 | 1 |
| 잘못된 자동 조치 | 0 | 0 |

| 통합 지표 | 값 |
| --- | --- |
| 장애당 사람 개입 | 0 (0/2) |
| 자동 처리율 (조치 실행) | 1.0 (2/2) |
| 귀속되지 않은 Incident·조치 | 0 |
| SSM 원복 | 2건 (1회차 14:45:36, 2회차 14:50:48, 각 풀 20 → 10) |

## 해석

- **신규 원인 자율 조치**: 사전 승인 조건(되돌림 가능·서비스 범위·근거 충분)을 만족한 첫 S03이 승인 요청 없이 실행·확인 완료. 사람 개입 0.
- **반복 원인**: 최근 실행 VERIFIED + 정의 지문 일치로 L3. 두 장애 모두 조치 실행 자동 처리(자기 해소 아님).
- **가드**: 사전 승인은 최근 실행 실패를 우회 0건(최근 상태 PAGED·ROLLED_BACK이면 L2 승인). 정의 지문이 다르면 L2. 되돌림 표시가 있는 runbook에 rollback이 없으면 기동 시 오류.
- 시험은 조건 충족 경로(L3)만 실행. 가드 경로(최근 실패 → L2, rollback 누락 → 기동 오류)는 단위 테스트로 확인.

## 한계와 위협 요인

- 장애 2건 1회. 사전 승인 runbook 1종(풀 상향)만 실행.
- 시험 시점 코드는 사전 승인 조기 반환 경로였고, 최종 정책은 이력 0건/최근 VERIFIED에서 같은 L3. 두 경우 모두 시험 결과와 같은 결론이나, 최종 코드 재실행 미실시.
- 가드 경로(최근 실패)는 실제 시험에서 유발하지 않음 → 단위 테스트 범위.
- 사전 승인은 운영자 선언. 되돌림 검증 실패 시 자동 되돌림·호출 경로가 마지막 방어선.
- MTTR 변동(133.6·113.8 s)은 실행별 근거 도착·확인 구간 차이.

## 원시 데이터

- `experiments/runs/p14/p14.json`, 로그 `p14-logs/{watch,work,load,approvals}.log`, 내보내기 `export.json`·`remediation.json`, 시나리오 사본 `scenario-{1,2}.toml`
- 실행: S03 `r-20261201-ba6b`·`ce1d` + 정답 `evaluation/ground-truth/<run_id>.json` (평가기 측만 읽음, git 제외)
- DB 스키마: `p8_p14`
- 시험: `intelligence/tests/test_remediation.py`(사전 승인 조건 행렬·최근 실패 L2·rollback 불변식·지문)

## 재현 명령

```bash
# 선행: make up, make llm-up, intelligence-db(localhost:5433), 모델 예열 3회
caffeinate -dimsu uv run --project intelligence python experiments/tools/remediation_trial.py --name p14 \
    --scenario evaluation/scenarios/S03-db-connection-pool-exhaustion.toml \
    --scenario evaluation/scenarios/S03-db-connection-pool-exhaustion.toml \
    --quiet-seconds 90 --gap-seconds 60 \
    --traces-dir infra/otel/output --out experiments/runs/p14/p14.json
```
