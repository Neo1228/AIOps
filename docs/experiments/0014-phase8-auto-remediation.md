# EXP-0014: Phase 8 — 장애 상관과 조치 자동화 (1차 시험: 조치 미실행, 원인 대표 오선정 발견)

- 날짜: 2026-11-29
- Phase / 작업: P8-01·P8-02 구현, P8-03 측정 1차 (이슈 #136)
- 코드 버전: 시험 `3549ec2` (`feat/phase8-auto-remediation`), 시험 후 수정은 아래 "시험 후 수정" 절 (재시험 전, 미측정)
- 관련 ADR: ADR-0015. 새 기술·의존성 0건 (SSM = 표준 라이브러리 `urllib`, 허용 AWS 서비스)

## 질문

- 장애 1건당 Incident 1건 가능 여부 (EXP-0013: 같은 장애 Incident 10건, 호출 3건)
- runbook·자율도 정책으로 사람 개입 없이 복구되는 장애 비율, MTTR, 잘못된 자동 조치 수
- 수동 기준선(호출 + 사람이 조치 명령 실행) 대비 사람 개입 수

## 조건

| 항목 | 값 |
| --- | --- |
| 시험 순서 | 감시자·Worker(`--runbooks intelligence/runbooks/testbed.toml`)·승인 모사 기동 → 무장애 부하 60 s → S03 → 장애 사이 무장애 부하 15 s·SSM 풀 크기 원복 → S06 → S03 (반복 서명 L3 확인 목적) → 종료 대기 20 s |
| 장애 단계 | 원본 시나리오의 [phases]만 교체한 사본: baseline 20 · inject 10 · hold 90 · remove 10 · recover 10 s, 1 RPS. 조치가 실험기 해제(remove)보다 먼저 장애를 해소해야 MTTR 집계 |
| 장애 | S03 `db.connection-hold` 10개(풀 최대 10 전체), S06 `provider.latency` 15 s |
| 조치 방식 | 대상 시스템 운영 기능만: usage-service DB 커넥션 풀 최대 크기 SSM 10 → 20 상향(`raise-db-pool-size`, 5초 주기 실행 중 반영, 조치 전 값 복원 = 되돌림, runbook 등급 L3). llm-provider 지연 = 운영 기능 없음(호출 측 timeout SSM은 재기동 필요, 요청 제한 없음) → runbook 없음 → L1 호출. 장애 주입 관리 API(`/admin/…`) 참조 금지 (`make lint-guardrails` R4) |
| 정책 | 등급 = min(runbook 등급, 근거 상한): 근거 충분 + 반복 서명 L3, 충분 + 새 서명 L2, 부족 L1. 근거 충분 = 원인 서비스 지지 알림 ≥ 2·과반 (시험 버전) |
| 상관 | 시간 겹침 onset ± 60 s + 서비스 겹침(이상 서비스 ∪ 근거 trace 경로 ∪ 원인 서비스), 판단 보류 그룹은 시간만, 새 장애 결정 전 10 s 대기 |
| 승인 모사 | AWAITING_APPROVAL 발견 즉시 `remediation approve` 실행 (사람 개입 1건 집계, 사람 반응 시간 미반영). 승인 시간 초과 120 s |
| 귀속 (평가기) | 장애 구성 알림 onset ∈ [inject 단계 시작, 실험기 해제 + 60 s] 다수결. 장애 시작 = inject 단계 시작(주입 요청 시작: 커넥션 점유 PUT은 사용 중 커넥션 반환 대기 포함, S03 1회차 0.4 s) |
| 저장 | 시험 전용 스키마 `p8_trial1` |
| 환경 | 호스트 macOS arm64, Docker Compose 스택(Main 관리), Ollama 호스트 기동(qwen2.5, 포트 11435) |
| 반복 | S03 2회, S06 1회 (총 실행 9.6분) |

## 결과

| 지표 | S03 1회차 | S06 | S03 2회차 |
| --- | --- | --- | --- |
| 장애당 Incident (장애 대표 + 판단 보류 호출) | 1 (구성 결정 11건) | 1 (구성 결정 9건) | 1 (구성 결정 5건) |
| MTTD (inject 시작 → 첫 귀속 Incident) | 28.1 s | 52.2 s | 37.9 s |
| 원인 대표 (분류 시점) | `agent-orchestrator invoke_agent timeout` (오선정) | `llm-provider POST /v1/chat/completions latency` | `usage-service POST /v1/quota-reservations timeout` |
| 조치 결정 | L1 PAGED `NO_RUNBOOK` | L1 PAGED `NO_RUNBOOK` | L1 PAGED `INSUFFICIENT_EVIDENCE` |
| 사람 개입 (호출 + 승인) | 1 + 0 | 1 + 0 | 1 + 0 |
| 자동 처리 (개입 0 + VERIFIED) | 0 | 0 | 0 |
| MTTR (조치 확인 기준) | 미측정 (조치 미실행, 실험기 해제로 종료) | 미측정 (같음) | 미측정 (같음) |
| 잘못된 자동 조치 | 0 (실행 조치 0건) | 0 | 0 |
| 실험기 SSM 원복 | 0건 (조치 미실행, 풀 크기 10 유지) | — | — |

| 비교 | 값 |
| --- | --- |
| 장애당 Incident: EXP-0013 S03 (상관 전) → 이번 S03 | 10 → 1 (서로 다른 실행, 같은 장애 메커니즘) |
| 장애당 사람 호출: EXP-0013 S03 → 이번 S03 | 3 → 1 (같음) |
| 수동 기준선 사람 개입 (정의) | 장애당 2 (호출 1 + 사람의 조치 명령 1) + 사람 반응 시간(미측정) |
| 이번 시험 사람 개입 | 장애당 1 (호출만, 조치는 사람 몫으로 남음 → 실제 복구 개입은 기준선과 같은 수준) |

## 해석

- 장애 상관: 3개 장애 모두 장애당 Incident 1건. 서비스·신호별 그룹 Incident(5~11건)가 CORRELATE로 묶여 호출 1건. 같은 서비스·연산의 오류 유형 차이(timeout·http_500)는 같은 서명
- 조치 0건 원인 1 (원인 대표 오선정, S03 1회차): 첫 Incident(onset 17:31:00, 지연 신호)의 근거 trace = 호출 측(agent-orchestrator) timeout만. 점유 상태에서 usage-service SERVER span은 30 s 획득 timeout 후에야 내보내짐 + 호출 CLIENT span 누락 → 분석 시점 trace에 피호출 측 부재. 이후 포화 신호(POOL_PENDING·POOL_TIMEOUT, usage-service) 근거가 도착했지만 대표는 첫 결정에 고정, 조치 계획도 첫 결정 직후 실행 → runbook 불일치 → L1 호출
- 조치 0건 원인 2 (근거 누적 전 계획, S03 2회차): 대표는 usage-service(포화 신호 선착)로 정확, 계획 시점 구성 알림 1건 → 근거 부족 → L1 호출. 30 s 안에 같은 서명 알림 4건 추가 도착
- 조치 0건 원인 3 (S06): 운영 기능 없는 원인 → 설계대로 L1 호출 (원인 서비스 llm-provider 정확)
- 상관 범위 연쇄: S03 1회차 해제 직후 LLM 대기 요청 일괄 처리 지연(onset 17:33:30, 2차 증상) → 별도 장애로 시작, 이후 S06 알림(17:34:30~)이 그 장애에 연결 → S06 대표 원인 = 2차 증상의 지연 서명. 장애 사이 무장애 구간(15 s + baseline 20 s)< 상관 window(60 s)
- 잘못된 자동 조치 0건은 실행 조치 0건의 결과 → 조치 정확도 근거로 사용 불가

## 시험 1 후 수정

| 수정 | 대상 원인 | 규칙 |
| --- | --- | --- |
| 원인 대표 재선정 (`Fault.lead`) | 원인 1 | 조치 계획 시점의 장애 구성원 전체로 대표 재선정. 순위 = 포화 신호 지지 수 → 오류 근거 수 → 전체 지지 수 (USE 순서, `metric.py` 신호 우선순위와 같은 방향) |
| 근거 신뢰도 | 원인 1·2 | 원인 서명의 최고 등급(포화 > 오류 > 지연) 지지 알림 ≥ 2 그리고 같은 등급 이상 경쟁 서명 지지 수 초과 |
| 근거 누적 대기 | 원인 2 | 근거 부족이면 대표 감지 후 60 s까지 계획 보류 (호출 지연 상한 60 s 증가) |
| 신규·반복 판정 | 원인 1 | 재선정 서명 기준, 이전 조치 기록·분류 결정에 같은 서명 존재 = 반복 |
| 상관 범위 연장 | 상관 연쇄 | 장애 최근 시각 = max(구성 onset, 조치 활동 시각: 진행 중 = 지금, 종료 = 종료 시각) → 조치 직후 2차 증상 연결 |
| 시험 도구 | 상관 연쇄·해제 선행 | hold 150 s, 장애 사이 = 조치 종료 + 새 알림 45 s 없음까지 부하 유지, 장애 시작 = inject 단계 시작 |

1차 시험 데이터로 재선정 규칙 사후 확인: S03 1회차 구성 알림 = 호출 측 오류 서명 5건·포화 지지 0건 vs usage-service 서명 포화 2건(POOL_PENDING·POOL_TIMEOUT) → 재선정 대표 usage-service, 신뢰도 충분 (같은 데이터 사후 계산, 실제 조치 효과 미측정)

## 시험 2·3 (수정 후 코드, 2026-11-29)

조건: 유지 150 s(감지·조치·확인 시간보다 긴 주입 구간), 장애 사이 신호 잠잠 45 s 대기·풀 크기 원복, 승인은 시험 스크립트가 즉시 승인(사람 승인 1회로 집계)

| 시험 / 장애 | 자율도·결과 | 조치 실행 → 확인 완료 | 주입 해제 예정 시각 | 사람 개입 | MTTD | MTTR |
| --- | --- | --- | --- | --- | --- | --- |
| 2 / S03 1회차 (새 서명) | L2 승인 → VERIFIED | 17:49:11 → 17:50:41 | 17:50:46 | 1 (승인) | 29.4 s | 155.2 s |
| 2 / S03 2회차 (반복 서명) | **L3 자율 → VERIFIED** | 17:53:06 → 17:53:41 | 17:54:49 | **0** | 26.7 s | **92.0 s** |
| 3 / S06 (반복 서명 존재 상태) | L1 사람 호출 (`NO_RUNBOOK`), 풀 크기 조치 0건 | — | — | 1 (호출) | 43.8 s | — |
| 3 / 기동 직후 | 직전 시험 2의 S03 장애 이력을 감지(onset 17:52:15) → L2 승인 → 풀 크기 조치 실행 | 17:56:46 → 17:56:56 | — | 1 | — | — |
| 3 / S03 | 감지 0건 (선행 오조치로 풀 크기 20 상태 → 증상 미발생) | — | — | 0 | — | — |

- 복구 시점 확인: 시험 2의 두 조치 모두 주입 해제 예정 시각 **이전**에 신호 정상화 → 실행기의 주입 해제가 아닌 조치의 효과 (L3: 해제 68 s 전)
- 오조치 검사(S06): 반복 서명(usage-service)이 있는 상태에서도 S06에 풀 크기 조치 0건, runbook 부재로 사람 호출 → 커넥션 포화 우선 규칙의 오적용 미발생
- 잘못된 자동 조치 1건(시험 3 기동 직후): 감시자가 기동 직후 Prometheus 이력의 이미 끝난 장애를 신규로 감지. 수정: 기동 시각 − 2분 이전 onset은 기준 학습에만 사용(재기동 직후 진행 중 장애는 재감지·멱등 처리). 시험 3의 S03 결과는 이 결함으로 무효
- 집계 (유효 장애 3건: 시험 2 S03 ×2, 시험 3 S06): 사람 개입 장애당 0.67회 (수동 기준 2회), 자동 처리율 1/3, 잘못된 자동 조치 0/3 (시험 3 기동 직후 1건은 결함으로 별도 집계)

## 한계와 위협 요인

- 조치 실행 0건 → MTTR·자동 처리율·L3 복구 사례·되돌림 동작 실측 0건. Phase 8 완료 조건(L3 사람 개입 0건 복구 사례, MTTR) 미충족
- 반복 1~2회, 장애 2종. 근거 등급·누적 대기 상수(2건, 60 s)는 초기값
- 원인 대표 재선정의 포화 우선 규칙: 포화가 증상인 장애(예: 하위 의존성 지연으로 풀 점유 장기화)에서 오조치 가능 → 확인 실패 → 되돌림 → 호출 경로로만 방어. 재시험에서 S06 계열 풀 포화 동반 여부 확인 필요
- 조치 방식 1종(풀 크기 상향). 점유 커넥션 자체는 해제되지 않음 → 장애 원인 제거가 아닌 완화. 상향 값(20) 유지 → 실험기가 장애 사이 원복(운영의 사후 정상화 모사)
- 승인 모사의 즉시 승인 → 실제 운영 MTTR에는 사람 반응 시간 추가
- 공통 진입 서비스가 모든 trace 경로에 포함 → 같은 시간대 다른 장애의 병합 가능성. 무장애 구간 시작 직후의 지연 이상(17:31:00, Ollama 첫 호출 지연 추정)이 장애 시작과 겹쳐 같은 장애로 병합

## 원시 데이터

- 결과: `experiments/runs/p8/trial1.json` (git 제외, 평가기 재계산 `--evaluate-only`), 로그 `experiments/runs/p8/trial1-logs/{watch,work,load,approvals}.log`, 호출 `pages.jsonl`, 내보내기 `export.json`(감지·Incident·분류 결정)·`remediation.json`(조치·전이), 시나리오 사본 `scenario-{1,2,3}.toml`, 실험기 출력 `fault-{1,2,3}.log`
- 실행: S03 `r-20261129-a880`, S06 `r-20261129-f311`, S03 `r-20261129-2adb` + 정답 `evaluation/ground-truth/<run_id>.json` (평가기 측만 읽음, git 제외)
- DB 스키마: `p8_trial1` (intelligence-db)
- 시험: `intelligence/tests/test_fault_correlation.py`(상관·서명·지연 근거 한정·대표 재선정·범위 연장), `intelligence/tests/test_remediation.py`(정책 행렬·실행·확인·되돌림·승인·시간 초과·근거 누적), `intelligence/tests/integration/test_postgres_remediation.py`(V0012, 감지 → 장애 → 승인 → 실행 → 확인, 반복 서명 L3), `tools/guardrails/test_guardrails.py`(`/admin/` 참조 금지)

## 재현 명령

```bash
# 선행: make up, make llm-up, intelligence-db(localhost:5433). Collector 출력 = 주 작업 사본 경로
uv run --project intelligence python experiments/tools/remediation_trial.py --name trial1 \
    --scenario evaluation/scenarios/S03-db-connection-pool-exhaustion.toml \
    --scenario evaluation/scenarios/S06-provider-latency.toml \
    --scenario evaluation/scenarios/S03-db-connection-pool-exhaustion.toml \
    --hold-seconds 90 --no-fault-seconds 60 --recover-seconds 10 --gap-seconds 15 --cooldown-seconds 20 \
    --traces-dir /Users/mz01-juwannam/Documents/AIOps/infra/otel/output --out experiments/runs/p8/trial1.json
uv run --project intelligence python experiments/tools/remediation_trial.py --name trial1 --evaluate-only \
    --out experiments/runs/p8/trial1.json
cd intelligence && uv run pytest tests/test_fault_correlation.py tests/test_remediation.py \
    && uv run pytest -m integration tests/integration/test_postgres_remediation.py
```
