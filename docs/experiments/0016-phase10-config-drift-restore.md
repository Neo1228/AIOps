# EXP-0016: Phase 10 — 설정 드리프트 복원과 자율 조치 가드

- 날짜: 2026-12-01
- Phase / 작업: Phase 10 (이슈 #141)
- 코드 버전: 시험 2 `feat/phase10-config-drift-restore` (P10-01·02 적용 후)
- 관련 ADR: ADR-0015. 새 기술·의존성 0건

## 질문

- 설정 변경으로 커넥션 풀 최대 크기가 기준값 미만으로 줄어든 원인의 자동 복원 가능 여부
- 설정 드리프트 복원과 기존 풀 상향 runbook이 같은 서비스·같은 신호에서 충돌하지 않는가
- 같은 원인 서명에 다른 원인군(설정 드리프트·커넥션 점유)이 섞일 때 반복 서명 자율 조치의 안전성
- Phase 9의 자동 처리율 상한(runbook 미지원 원인)을 넓히면 사람 개입이 줄어드는가

## 조건

| 항목 | 값 |
| --- | --- |
| 시험 순서 | 감시자·Worker·승인 모사 기동 → 무장애 75 s → S10 → S10 → S03 → S03, 장애 사이 75 s·SSM 원복 |
| 장애 | S10 `config.parameter` 풀 10 → 2 + 점유 2(무관 변경 4개 포함), S03 `db.connection-hold` 10개 |
| 장애 단계 | baseline 20 · inject 10 · hold 150 · remove 10 · recover 20 s, 1 RPS |
| runbook 순서 | 1) 설정 드리프트 복원: 적용 조건 = SSM 풀 크기 < 기준값 10 → 10으로 복원. 2) 상향: 적용 조건 = 현재 값 ≠ 20 → 20으로 상향 |
| 자율도 정책 | 등급 = min(runbook 상한, 근거 상한). 근거 상한: 부족 = L1, 충분 + 신규 = L2, 충분 + 반복 + **같은 서명에서 이 runbook 검증 완료 이력** = L3 |
| 승인 모사 | AWAITING_APPROVAL 발견 즉시 승인(사람 승인 1회), 지연 0 s·시간 초과 120 s |
| 수동 기준선 | 장애당 사람 개입 2회 (Phase 9와 동일 정의) |
| 환경 | 호스트 macOS arm64, Docker Compose 스택, Ollama 호스트(qwen2.5, 11435), 호스트 절전 방지(`caffeinate`) |
| 반복 | 4장애 1회, 17분 |

## 결과

### 시험 2 (최종)

| 지표 | S10 1회차 | S10 2회차 | S03 1회차 | S03 2회차 |
| --- | --- | --- | --- | --- |
| 실행 | `r-20261201-cd48` | `r-20261201-3b56` | `r-20261201-36fe` | `r-20261201-b258` |
| 분류 근거 | 신규·충분 | 반복·충분 | 반복·충분 | 신규·충분 |
| 선택 runbook | 복원 | 복원 | 상향 | 미해당 |
| 자율도 | L2 승인 | L3 자율 | L2 승인 (가드) | L1 호출 |
| 조치 | 풀 2 → 10 | 풀 2 → 10 | 풀 10 → 20 | — |
| MTTD | 43.0 s | 37.4 s | 31.8 s | 30.0 s |
| MTTR | 113.7 s | 117.3 s | 131.7 s | 미해당 |
| 사람 개입 (호출 + 승인) | 1 (승인) | 0 | 1 (승인) | 1 (호출) |
| 대표 원인 | usage-service timeout | usage-service timeout | usage-service timeout | **llm-provider latency (오분류)** |

| 통합 지표 | 전체 4건 | 오분류 1건 제외 3건 |
| --- | --- | --- |
| 장애당 사람 개입 | 0.75 (3/4) | 0.67 (2/3) |
| 자동 처리율 | 0.25 (1/4) | 0.33 (1/3) |
| 장애당 Incident | 1 / 1 / 1 / 1 | 1 / 1 / 1 |
| 잘못된 자동 조치 | 0 | 0 |
| 귀속되지 않은 Incident·조치 | 0 | 0 |
| SSM 원복 | 1건 (S03 1회차 상향 20 → 10) | — |

### 시험 1 (부분, 호스트 절전으로 S03 무효)

| 지표 | S10 1회차 | S10 2회차 | S03 1회차 | S03 2회차 |
| --- | --- | --- | --- | --- |
| 실행 | `r-20261201-6c94` | `r-20261201-204f` | `r-20261201-df22` | `r-20261201-1d0c` |
| 자율도 | L2 승인 | L3 자율 | L1 호출 (근거 부족) | L1 호출 |
| 조치 | 풀 2 → 10 | 풀 2 → 10 | — | — |
| MTTR | 153.8 s | 96.1 s | 미해당 | 미해당 |
| 유효성 | 유효 | 유효 | 무효 (hold 78분, 호스트 절전) | 무효 |

- 시험 1의 S10 복원은 두 번 모두 VERIFIED → 복원 runbook 동작 재현.
- 시험 1의 S03 1회차는 호스트 절전 전에 근거 부족으로 L1 호출로 종료(대표 원인 지지 알림 1건). 절전으로 주입 해제가 78분 지연돼 실행 시간·MTTR 사용 제외.
- 시험 1의 S03 2회차는 절전 복귀 후 Ollama 대기열 영향으로 llm-provider 지연이 대표 원인이 됨 → 시험 2와 같은 오분류 유형.

## 해석

- **설정 드리프트 복원**: S10 2회 모두 풀 2 → 10 복원 후 확인 완료. 현재 값 2 < 기준값 10 조건으로 복원 runbook이 선택되고, 값이 기준값(10)인 S03에서는 상향 runbook으로 넘어감 → 같은 서비스·신호에서도 조치 충돌 0건, 잘못된 자동 조치 0건.
- **자율 조치 가드**: S03 1회차는 반복 서명(같은 서명의 S10 이력)이지만 상향 runbook의 검증 이력이 0건이라 L3가 아닌 L2 승인. 승인 후 조치·확인 완료. 서명 혼합으로 다른 원인군의 이력이 자율 조치 근거가 되는 경로 차단 확인.
- **자동 처리율**: S10 2회차가 L3 자율(사람 개입 0)로 처리되며 설정 드리프트 원인군의 자동 복구 사례 확보. 전체 자동 처리율은 0.25로 Phase 9(0.33)보다 낮지만, 원인은 오분류 1건(아래)과 S03 1회차의 가드 승인 때문.
- **오분류 발견**: S03 2회차는 주입 6 s 전(llm-gateway 지연 알림 onset 10:55:30, 주입 10:55:36)에 시작한 지연 신호가 장애 대표를 선점 → llm-provider 지연으로 분류, runbook 없음 → L1 호출. 직전 S03 1회차 복구 중 LLM 대기열 지연이 장애 사이 잠잠 대기(45 s) 조건에서 빠진 신호라 다음 장애로 연결. EXP-0014 시험 1의 2차 증상 병합과 같은 유형.
- **대표 원인 선정**: 시험 1·2 모두 대표 결정이 첫 알림 1건에 고정. 같은 장애의 포화 신호가 뒤늦게 도착해도 대표를 다시 계산하지 않아 오분류가 사람 호출로 연결.

## 한계와 위협 요인

- 장애 4건 1회 실행. 설정 드리프트 자동 복구 사례는 2회(승인 1·자율 1).
- 승인 모사 즉시 처리 → 실제 운영 MTTR에는 사람 반응 시간이 추가.
- 복원 기준값 10은 배포 기준값이며, 운영에서 기준값을 변경한 경우 드리프트로 오판 가능.
- 오분류 1건은 상관·대표 선정 결함이며 자동 처리율·사람 개입 수치 하락 요인. 전체 수치와 오분류 제외 수치를 함께 기재.
- 시험 1은 호스트 절전으로 S03 구간 신뢰 불가. 절전 방지(`caffeinate`)는 시험 2부터 적용.
- Ollama 대기열·호스트 다른 컨테이너 부하가 확인 구간에 영향 가능.

## 원시 데이터

- 시험 2: `experiments/runs/p10b/p10b.json`, 로그 `experiments/runs/p10b/p10b-logs/{watch,work,load,approvals}.log`, 내보내기 `export.json`·`remediation.json`, 시나리오 사본 `scenario-{1,2,3,4}.toml`
- 시험 1: `experiments/runs/p10/p10.json`, `p10-logs/`
- 실행: S10 `r-20261201-cd48`·`3b56`, S03 `r-20261201-36fe`·`b258` + 정답 `evaluation/ground-truth/<run_id>.json` (평가기 측만 읽음, git 제외)
- DB 스키마: `p10`(시험 1), `p10b`(시험 2)
- 시험: `intelligence/tests/test_remediation.py` (아래 조건 선택·서명별 runbook 이력 가드·정책 행렬)

## 재현 명령

```bash
# 선행: make up, make llm-up, intelligence-db(localhost:5433). Collector 출력 = 주 작업 사본 경로
caffeinate -dimsu uv run --project intelligence python experiments/tools/remediation_trial.py --name p10b \
    --scenario evaluation/scenarios/S10-config-change.toml \
    --scenario evaluation/scenarios/S10-config-change.toml \
    --scenario evaluation/scenarios/S03-db-connection-pool-exhaustion.toml \
    --scenario evaluation/scenarios/S03-db-connection-pool-exhaustion.toml \
    --traces-dir infra/otel/output --out experiments/runs/p10b/p10b.json
```
