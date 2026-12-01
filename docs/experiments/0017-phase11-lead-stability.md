# EXP-0017: Phase 11 — 대표 원인 안정성과 자율 조치 이력 최신성

- 날짜: 2026-12-01
- Phase / 작업: Phase 11 (이슈 #143)
- 코드 버전: 시험 3 `feat/phase11-lead-stability` (P11-01·02 적용 후)
- 관련 ADR: ADR-0015. 새 기술·의존성 0건

## 질문

- 같은 장애에서 호출 측 오류·지연 알림이 먼저 도착해 대표 원인을 선점하는 문제를 포화 근거 대기로 축소 가능 여부
- 반복 서명 자율 조치(L3)가 같은 runbook의 최근 실행 실패 이후에도 유지되는가
- 장애 사이 잔여·콜드스타트 지연 신호가 다음 장애의 대표를 빼앗는가

## 조건

| 항목 | 값 |
| --- | --- |
| 시험 순서 | 감시자·Worker·승인 모사 기동 → 무장애 75 s → S03 → 장애 사이 90 s 잠잠·60 s 무장애 → S03 |
| 장애 | S03 `db.connection-hold` 10개(풀 최대 10 전체) |
| 장애 단계 | baseline 20 · inject 10 · hold 150 · remove 10 · recover 20 s, 1 RPS |
| 대표 원인 | 근거 순위 = 포화 신호 지지 수 → 오류 근거 수 → 전체 지지 수 (USE 순서). 대표 서명에 포화 근거가 없으면 대표 감지 후 60 s까지 계획 보류 |
| 자율도 | 등급 = min(runbook 상한, 근거 상한). L3 = 충분 + 반복 + 같은 서명·runbook의 **가장 최근** 실행 결과 VERIFIED |
| 사전 예열 | Ollama 기동 후 llm-provider에 소형 모델 요청 3회(첫 호출 3.0 s, 이후 0.3~0.4 s) 후 시험 시작 |
| 승인 모사 | AWAITING_APPROVAL 즉시 승인(사람 승인 1회) |
| 환경 | 호스트 macOS arm64, Docker Compose 스택, Ollama 호스트(qwen2.5, 11435), 절전 방지(`caffeinate`) |
| 반복 | 장애 2건 1회, 12분 |

## 결과

### 시험 3 (최종)

| 지표 | S03 1회차 | S03 2회차 |
| --- | --- | --- |
| 실행 | `r-20261201-dce5` | `r-20261201-7c4c` |
| 첫 감지 신호 | POOL_PENDING(포화) | POOL_PENDING(포화) |
| 분류 근거 | 신규·충분 | 반복·충분 |
| 자율도 | L2 승인 | L3 자율 |
| 조치 | 풀 10 → 20 | 풀 10 → 20 |
| MTTD (inject 시작 → 첫 귀속 Incident) | 34.7 s | 37.1 s |
| 조치 실행 (시작 기준) | 70.0 s | 66.4 s |
| MTTR (inject 시작 → 확인 완료) | 121.5 s | 122.6 s |
| 사람 개입 (호출 + 승인) | 1 (승인) | 0 |
| 장애 대표 Incident (구성 결정) | 1 (9건 상관) | 1 (14건 상관) |
| 잘못된 자동 조치 | 0 | 0 |

| 통합 지표 | 값 |
| --- | --- |
| 장애당 사람 개입 | 0.5 (1/2) |
| 자동 처리율 | 0.5 (1/2) |
| 귀속되지 않은 Incident·조치 | 0 |
| SSM 원복 | 1건 (2회차 상향 20 → 10) |

### 시험 1 (부분, 2회차 준비 실패로 중단)

- S03 1회차: 조치 L2 승인 → VERIFIED(풀 10 → 20), 시작 11:42:30 → 확인 11:45:58.
- 같은 시간대에 llm-provider 지연 장애가 별도 group_key(`8edd194b…`)로 생성되어 L1 호출. 해당 지연의 onset(11:42:25)은 S03 실행 시작(11:42:30)보다 5초 이르므로 콜드스타트 지연이 독립 장애로 분리된 사례. S03 장애 group_key(`f318c03c…`)와 다름 → 같은 장애의 중복 재계획이 아닌 별개 장애.
- 2회차 준비 단계 `ReadTimeout`으로 중단. 주입 해제는 1회차에서 확인(cleanup_verified=True).

### 시험 2 (무효)

- 12:01:46 intelligence DB가 복구(redo)를 수행하며 감시자·Worker 연결 단절(exit code 3). 이후 장애 신호 미수집으로 측정 무효.

## 해석

- **대표 안정성**: 두 S03 모두 첫 알림이 포화 신호(POOL_PENDING)였고 대표가 usage-service로 유지. 시험 1에서 대표를 선점했던 호출 측 오류·콜드스타트 지연은 사전 예열과 포화 근거 대기로 시험 3에서 미발생.
- **자율 조치**: 2회차는 반복 서명 + 같은 runbook 최근 결과 VERIFIED로 L3 즉시 실행, 사람 개입 0. 1회차는 신규 서명 L2 승인.
- **MTTR**: 121.5·122.6 s. Phase 9(109.2~109.8 s)보다 길지만 시험 조건(장애 사이 90 s·예열)이 달라 직접 비교 대상에서 제외.
- **가드 최신성**: 시험 3의 2회차 L3는 1회차 VERIFIED 직후의 반복 실행. 검증 후 실패 시 L2 회귀는 단위 테스트로 확인(같은 서명·runbook 최근 결과 PAGED → L2 승인).

## 한계와 위협 요인

- 장애 2건 1회 실행. S06(지연만 있는 원인)은 이번 시험에 없어, 포화 근거 대기로 인한 호출 지연(최대 60 s)은 단위 테스트로만 확인.
- 사전 예열은 측정 조건(콜드스타트 제외)이며, 운영에서 기동 직후 지연은 별도 탐지 대상.
- 시험 1(준비 타임아웃), 시험 2(DB 복구)로 같은 구성을 세 번 실행. 인프라 불안정이 측정 재현성 위협.
- 승인 모사 즉시 처리 → 실제 MTTR에는 사람 반응 시간 추가.
- runbook 정의(값) 변경은 이력에 남지 않아, 정의를 바꾼 뒤에도 과거 VERIFIED 이력으로 L3 허용 가능 → 별도 항목(STATUS 열린 질문).

## 원시 데이터

- 시험 3: `experiments/runs/p11c/p11c.json`, 로그 `experiments/runs/p11c/p11c-logs/{watch,work,load,approvals}.log`, 내보내기 `export.json`·`remediation.json`, 시나리오 사본 `scenario-{1,2}.toml`
- 시험 1·2: `experiments/runs/p11/`, `experiments/runs/p11b/`, DB 스키마 `p8_p11`·`p8_p11b`
- 실행: S03 `r-20261201-dce5`·`7c4c` + 정답 `evaluation/ground-truth/<run_id>.json` (평가기 측만 읽음, git 제외)
- DB 스키마: `p8_p11c`
- 시험: `intelligence/tests/test_remediation.py` (포화 근거 대기, 지연·오류 대표 대기, 최근 결과 가드)

## 재현 명령

```bash
# 선행: make up, make llm-up, intelligence-db(localhost:5433), 콜드스타트 제외용 예열 3회
caffeinate -dimsu uv run --project intelligence python experiments/tools/remediation_trial.py --name p11c \
    --scenario evaluation/scenarios/S03-db-connection-pool-exhaustion.toml \
    --scenario evaluation/scenarios/S03-db-connection-pool-exhaustion.toml \
    --quiet-seconds 90 --gap-seconds 60 \
    --traces-dir infra/otel/output --out experiments/runs/p11c/p11c.json
```
