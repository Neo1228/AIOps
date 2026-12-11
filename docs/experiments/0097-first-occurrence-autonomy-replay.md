# EXP-0097: 첫 발생 원인의 자율 조치 범위 - 구조적 사전 승인 재생 전후 비교

- 날짜: 2026-12-09
- Phase / 작업: Phase 16 후속, STATUS 열린 질문 2 (첫 발생 원인의 L2 승인 축소)
- 코드 버전: 기준선 `03108d8` (HEAD 소스), 변경 후 = 같은 커밋 + 미커밋 변경 (ADR-0072 구현분)
- 관련 ADR: ADR-0072, ADR-0070, ADR-0015. 관련 실험: EXP-0020(사전 승인 runbook), EXP-0032(무효 시험), EXP-0095(재생 도구)

## 질문

- 기록된 첫 발생 승인(L2)이 현재 정책·배포 runbook 목록에서 얼마나 남아 있는가
- 운영자 선언이 없는 runbook의 첫 발생 승인을 구조 조건과 근거 보강으로 줄이면, 오조치·사람 호출을 늘리지 않고 사람 개입이 줄어드는가
- 운영자가 `requires_approval = true`로 명시한 runbook과 오류 근거만 있는 장애는 계속 L2인가

## 조건

| 항목 | 값 |
| --- | --- |
| 방식 | 오프라인 재생(EXP-0095 `experiments/tools/lead_replay.py`). 기록된 알림·Incident를 5 s tick으로 상관·대표 선정·조치 계획 보류·`autonomy`에 재입력. 실스택·DB·Docker·Ollama·장애 주입 미사용 |
| 입력 | 시험 34개 중 무효 시험 2개(p19·p19b) 제외 32개, 완료·정답 서비스 있는 장애 실행 55건. 민감도 절은 무효 포함 57건 |
| 무효 제외 근거 | EXP-0032 "무효 시험": p19·p19b는 두 프로세스가 같은 스택에서 동시 실행, 결과 사용 금지. EXP-0095 재생은 이 2건을 보류 집합에 포함(57건). `evaluation/invalidated-runs.toml`에는 미등재 |
| 정답 | 평가기 측 시험 결과 JSON(`metrics.faults`)의 정답 서비스·장애 구간만 사용. 분석 코드는 미접근 (R4) |
| 소스 비교 | 기준선 = `git archive 03108d8 intelligence/src`, 변경 후 = 작업 트리. 도구·입력·정책 입력 동일, 소스만 상이 |
| 분할 규칙 | 개발 = 실행 날짜 ≤ 20261202(p9~p18d, 40건), 보류 = 20261207(p19c~p28o, 15건). EXP-0095 분할 그대로. 분할 전 알림 목록 열람 2건(`r-20261207-37e8`·`r-20261207-462b`) 제외 결과 별도 보고(13건) |
| 설계 규칙 확정 시점 | 규칙(구조 조건, 포화 근거 보강, 운영자 명시 우선)은 ADR-0020의 선언 조건과 ADR-0070의 USE 근거 순서에서 도출. 근거 등급 분포(전 시험 합본)를 규칙 확정 전에 열람했으므로 보류 집합은 비열람 시험이 아니라 비회귀 확인 용도 |
| 재생 가정 | 근거 trace 경로 = 진입 서비스 `chat-api`, 판정 시각 = max(수신, Incident 감지), 같은 장애·같은 runbook의 기록된 실행이 있으면 그 결과 사용, 없으면 정답 서비스 조치 = VERIFIED(확인 신호 미재현), 승인 대기 = 기록된 승인 지연 중앙값(31.0 s 표본 16건, 무효 제외 팔 30.9 s 표본 14건, 승인자 = 시험 하네스 고정 지연, 사람 지연 아님) |
| 환경 | 호스트 macOS arm64, Docker 미가동 |

비교 팔(arm):

| 팔 | runbook 목록 | `requires_approval` | 의미 |
| --- | --- | --- | --- |
| A1 | `testbed.toml`(배포 목록) | 목록 값 그대로(3종 `false`) | 배포 설정에서 첫 발생 승인이 남는지, 변경이 배포 동작을 바꾸는지 |
| A2 | `testbed-approval.toml` | 목록 값 그대로(2종 `true` 명시) | 운영자 명시 요구가 구조 조건에 우선하는지 |
| A3 | `testbed.toml` | 전부 미선언(`--approval-flag unset`) | 운영자 선언 없는 새 runbook의 첫 발생 |
| A3 구조만 | A3 + 근거 보강 해제(`--saturation-evidence -1`) | 전부 미선언 | 절제: 근거 보강의 효과 분리 |
| S1 | A3 + 무효 시험 포함 | 전부 미선언 | 민감도(EXP-0095와 같은 57건) |

지표 정의는 EXP-0095와 같고 아래를 추가(`lead_replay.py`).

| 지표 | 정의 |
| --- | --- |
| 첫 발생 계획 | 같은 대표 서명의 이전 장애가 없는 계획(`novelty = NEW`) |
| 첫 발생 L2 승인 | 첫 발생 계획 중 승인 1건 이상 |
| 첫 발생 L3 근거 | `declared`(운영자 사전 승인), `derived`(구조적 사전 승인) |
| MTTR 대용 | 장애 주입 시작 → 정답 서비스 대표 계획의 확인 완료 시각. 기록 종료 시각에서 기록된 승인 대기를 빼고 이 정책의 승인 대기(중앙값 30.9 s 가정)를 더해 보정. 승인 대기 보정이 차이의 전부이므로 실제 사람 지연은 미반영 |

## 결과

### 1. 첫 발생 승인의 기록 현황 (재생 아님)

| 항목 | 값 | 원시 경로 |
| --- | --- | --- |
| 기록된 승인(`APPROVED`) 전이 | 16건(장애 목록 있는 시험 34개 중 15개), 승인자 전부 `trial-operator`(시험 하네스) | `experiments/runs/p*/p*-logs/remediation.json` |
| 그중 첫 발생(NEW) | 14건 전부 DB 풀 runbook(`raise-db-pool-size`·`restore-db-pool-size`). 사전 승인 도입(EXP-0020) 전 코드 시험 5건(p9·p10·p10b·p11c·p12), 승인 요구 변형 목록(`testbed-approval.toml`) 시험 9건(p18·p18d·p19·p19b·p19c·p20a·p20b·p21a·p21b) | 같은 파일, 시험 설정 `settings.runbooks` |
| 그중 반복(REPEAT) | 2건(p10b DB 풀, p26d 제공자 지연: 직전 실행 실패 뒤 L2) | 같은 파일 |

- 배포 목록(`testbed.toml`)의 사전 승인 도입 뒤 시험에서 첫 발생 승인은 0건

### 2. 배포 설정과 명시 요구 (A1·A2): 전후 동일

| 지표 (55건) | A1 기준선 | A1 변경 후 | A2 기준선 | A2 변경 후 |
| --- | --- | --- | --- | --- |
| 조치 계획 있는 장애 | 44 | 44 | 43 | 43 |
| 사람 호출 | 2 | 2 | 10 | 10 |
| 사람 승인 | 0 | 0 | 19 | 19 |
| 장애당 사람 개입 | 0.0364 | 0.0364 | 0.5273 | 0.5273 |
| 자동 처리 | 41 (0.7455) | 41 (0.7455) | 14 (0.2545) | 14 (0.2545) |
| 오조치 | 0 | 0 | 0 | 0 |
| 사람 호출 정밀도 대용 | 1.0 | 1.0 | 1.0 | 1.0 |
| 첫 발생 계획 (선언 L3 / L2 승인) | 31 (29 / 0) | 31 (29 / 0) | 31 (0 / 19) | 31 (0 / 19) |

- 계획이 달라진 장애 0건(A1·A2 모두): 배포 동작 불변, 명시 `true` 유지 확인
- A2 사람 호출 10건은 전부 runbook 없음 L1 호출(승인 요구 목록에 제공자 지연 runbook 없음: 첫 발생 8건·반복 2건)

### 3. 운영자 선언이 없는 runbook (A3): 구조적 사전 승인 전후

| 지표 | 분할 | 기준선 | 변경 후 |
| --- | --- | --- | --- |
| 장애 수 | 전체 / 개발 / 보류 / 보류 열람 제외 | 55 / 40 / 15 / 13 | 동일 |
| 첫 발생 L2 승인 | 전체 | 28 | 9 |
| | 개발 | 16 | 5 |
| | 보류 | 12 | 4 |
| | 보류, 열람 제외 | 10 | 4 |
| 사람 승인 | 전체 | 28 | 9 |
| 사람 호출 | 전체 | 2 | 2 |
| 장애당 사람 개입 | 전체 | 0.5455 | 0.2 |
| | 개발 | 0.425 | 0.15 |
| | 보류 | 0.8667 | 0.3333 |
| | 보류, 열람 제외 | 0.8462 | 0.3846 |
| 자동 처리 | 전체 | 13 (0.2364) | 33 (0.6) |
| | 개발 | 13 (0.325) | 25 (0.625) |
| | 보류 | 0 (0.0) | 8 (0.5333) |
| 오조치 | 전체 | 0 | 0 |
| 오자동 해소 | 전체 | 0 | 0 |
| 사람 호출 정밀도 대용 | 전체 | 1.0 | 1.0 |
| 구조적 사전 승인 L3 계획 | 전체 | 0 | 19 (전부 첫 발생, 전부 VERIFIED) |
| MTTR 대용 평균 / 중앙값 | 전체 | 146.1 s / 147.4 s (40건) | 130.6 s / 120.8 s (41건) |

- 변경 영향 장애 20건(개발 12·보류 8, `compare-A3-undeclared.txt`): 19건은 DB 풀 첫 발생 L2 → L3, 1건(`r-20261201-204f`)은 승인 대기 30.9 s가 앞 장애의 활동 시각을 늘려 기준선에서만 계획 소실(재생 상관 효과)
- 근거 보강 해제(A3 구조만)와 변경 후 결과 동일(승인 9·개입 11·자동 33): 기록의 구조 조건 충족 계획 19건 전부 포화 근거(POOL_PENDING·POOL_TIMEOUT)가 있어 근거 보강이 결과를 바꾸는 입력 0건. 보강 효과는 단위 시험(기록 알림 fixture)으로만 확인
- 남은 승인 9건은 전부 제공자 지연 첫 발생(S06 9건: p9·p13b·p13e·p13f·p17·p22b·p22c·p24·p25). 사유: runbook에 적용 조건(`check`) 없음, 근거가 오류·timeout 등급뿐(포화 신호 없음)
- 민감도(S1, 무효 시험 p19·p19b 포함 57건): 승인 30 → 9, 개입 34 → 13(0.5965 → 0.2281), 자동 13 → 33, 오조치 0 → 0. 무효 2건은 기록상 확인 실패(PAGED, 되돌림 실행)였고, 변경 후에는 L3 + 확인 실패로 승인 없이 호출 1건씩만 집계(기준선은 승인 1 + 호출 1)

### 4. 안전성 근거

| 항목 | 값 | 원시 경로 |
| --- | --- | --- |
| 계획 중 정답 서비스 대표 | 44건 중 44건(변경 후 A3), L2 이상 계획의 오조치 0건 | `replay-A3-undeclared-after.json` `summary.all` |
| 오조치 비율 상한(근사) | 0건 관측 → 95% 상한 약 3/44 = 6.8%(계획 독립 가정, 3의 법칙) | 계산 |
| 구조 조건 충족 runbook의 기록된 실제 실행(무효 제외) | DB 풀 26건(첫 발생 16·반복 10) 전부 VERIFIED | `recorded-outcomes.txt` |
| 포화 근거 없는 제공자 지연 runbook의 기록된 실제 실행 | 7건 중 VERIFIED 2건(첫 발생 4건 중 1건), PAGED 5건 | 같은 파일 |
| 확인 실패 뒤 안전 동작 | 실제 실행 뒤 PAGED 5건 전부 `ROLLBACK_EXECUTED` 선행 후 `VERIFICATION_FAILED` 호출 | 같은 파일 |
| 재생 가정 의존 | 변경 후 A3 구조적 L3 첫 발생 19건 중 기록된 실제 결과 사용 16건, 가정(정답 서비스 = VERIFIED) 3건 | `replay-A3-undeclared-after.json` `faults[*].plans[*].assumption` |

- 포화 근거 없는 제공자 지연의 실제 확인 성공률 2/7(낮음): 근거 보강 하한 유지(ADR-0072 단계 검토)

## 해석

- 질문 1: 사전 승인 도입 뒤 배포 설정의 첫 발생 승인은 0건. EXP-0095가 지목한 "첫 발생 L2 승인 지배"는 기록된 승인 16건 중 14건이 도입 전 코드·승인 요구 변형 목록 시험에서 발생한 결과이고, 배포 목록 재생(A1)의 사람 개입 2건은 전부 확인 실패 호출
- 질문 2: 운영자 선언 없는 runbook에서 구조적 사전 승인은 같은 입력에서 첫 발생 승인 28 → 9, 장애당 개입 0.5455 → 0.2, 오조치·호출 증가 0. DB 풀 두 runbook은 선언 없이 선언 L3와 같은 결과(A1과 구조 조건 충족 계획의 결과 일치)
- 질문 3: 명시 `true` 목록(A2) 전후 동일. 제공자 지연 첫 발생(9건)은 구조·근거 조건 미충족으로 L2 유지
- 개선은 선언 부재 가정(A3)에서의 개선이며 배포 설정(A1) 지표는 불변. 새 runbook 추가 시 운영자 선언 없이 얻는 자율도에 한정

## 한계와 위협 요인

- 재생: 조치 결과 가정(구조적 L3 19건 중 3건), 승인 대기는 시험 하네스 고정 지연(30.9 s)이라 사람 지연 미반영. MTTR 대용 차이는 승인 대기 가정치의 산술 결과
- A3는 "선언 부재" 가정 팔: 배포 목록에 선언 없는 runbook이 실제로 없어 실스택·실운영 시험 0건. 구조적 사전 승인 경로(`preapproval = derived`)의 실제 실행 0건
- 승인자가 시험 하네스라 사람 승인자가 오진단을 반려했을 가능성(승인의 안전 이득) 측정 불가. 기록된 승인 16건 중 반려 0건
- 구조 조건 충족 실행 표본: DB 풀 runbook 2종, 성공 26/26. 다른 runbook 종류·장애 종류는 미검증. 오조치 비율 상한은 근사
- 근거 보강 조건이 결과를 바꾸는 기록 입력 0건. 안전 이득은 단위 시험으로만 확인
- 보류 집합은 근거 분포를 열람한 뒤 규칙을 확정해 비열람 검증이 아님. 열람 제외(13건) 결과 별도 보고
- 무효 시험 p19·p19b 제외는 EXP-0032 문서 근거이고 `evaluation/invalidated-runs.toml` 미등재 상태. 민감도(S1)로 포함 결과 병기
- 재생 충실도: EXP-0095와 같은 도구(대표 일치 53/55). 상관 재현 한계 동일
- `make kpi` 17/569 재집계 미실시(Docker·DB 미가동). 569는 Incident 단위 합산이라 장애 단위 지표와 직접 비교 불가

## 원시 데이터

- 재생 결과(팔별 전·후 JSON, 장애 실행별 계획·근거·승인): `docs/evidence/2026-12-09/first-occurrence/replay-{A1-declared,A2-approval-required,A3-undeclared,S1-undeclared-incl-invalid}-{before,after}.json`, `replay-A3-structure-only-after.json`, 표준 출력 `*.stdout.txt` — 로컬 보관(ADR-0082, sha256 manifest)
- 전후 비교표·채점 대상 run_id 목록(분할별): `compare-{A1-declared,A2-approval-required,A3-undeclared,S1-undeclared-incl-invalid}.txt`
- 계획 분포(발생 × runbook × 등급 × 근거 × 결과): `breakdown.txt`
- 기록된 실제 조치 실행 집계: `recorded-outcomes.txt`
- 기준선 커밋: `before-source-commit.txt`
- 입력(git 제외): `experiments/runs/p*/p*.json`, `experiments/runs/p*/p*-logs/{export,remediation}.json`
- 단위 시험 입력: `intelligence/tests/fixtures/recorded_alerts/first_occurrence_{saturation,error_only}.json`(p19c `r-20261207-65c2`, p25 `r-20261207-4d7f`)

## 재현 명령

```bash
# DB·Docker·Ollama 불필요. 원시 데이터 experiments/runs/p*/ 필요 (git 제외)
docs/evidence/2026-12-09/first-occurrence/reproduce.sh
cat docs/evidence/2026-12-09/first-occurrence/compare-A3-undeclared.txt

# 코드 시험
cd intelligence && uv run --locked ruff check . && uv run --locked ruff format --check . && uv run --locked pytest -q

# 단위 시험 입력 재추출 예
uv run --project intelligence python experiments/tools/lead_replay.py --label fixture --out /dev/null \
    --trial p19c --fixture-run r-20261207-65c2 --fixture-out intelligence/tests/fixtures/recorded_alerts/first_occurrence_saturation.json
```
