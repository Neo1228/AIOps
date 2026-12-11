---
id: ADR-0072
title: 첫 발생 원인의 자율 조치 범위 - 구조적 사전 승인
status: accepted
tech: []
date: 2026-12-09
phase: Phase 16
supersedes:
---

## 문제

- STATUS 열린 질문 2: EXP-0095·ADR-0070이 "자동 처리율은 첫 발생 원인의 L2 승인이 지배"라고 판단(p7·p8·p9 합산 17/569 = 0.0299, `docs/guides/automation-kpi.md`)
- 현 정책(`policy.confidence_cap`): 첫 발생(NEW) 원인은 운영자가 runbook에 `requires_approval = false`를 선언한 경우에만 L3, 선언 없으면 승인 요청(L2). 선언의 기본값 = 승인 필요(`true`)
- 새 runbook을 추가할 때마다 운영자 선언 1비트가 필요하고, 선언은 조치 구조·근거 강도 점검 대상 아님(선언된 제공자 지연 runbook은 적용 조건 없음)
- 결정 대상: 선언 없는 runbook의 첫 발생 승인을 기계 점검 조건으로 줄이는 방안, 그때 오조치(wrong auto action) 비증가 여부

## 기존 방식

| 구성 | 규칙 | 위치 |
| --- | --- | --- |
| 자율도 | 등급 = min(runbook 상한, 근거 신뢰도 상한). 충분한 근거에서 L3 = 반복 + 최신 VERIFIED·지문 일치, 또는 선언 사전 승인(`false`) + 되돌림 가능 + 서비스 범위 + (이력 0건 또는 최신 VERIFIED). 그 밖 L2 | `remediation.domain.policy` |
| 확인 실패 | 확인 시간 초과 → 되돌림(있으면) → 호출. 등급과 무관 | `RunRemediation._verify` |
| 승인 시간 초과 | AWAITING_APPROVAL 만료 → PAGED(fail-safe) | `RunRemediation._advance` |
| 정의 지문 | 정의 변경 시 이력 불일치 → L2 | `Runbook.fingerprint` |

## 측정 근거

재생 도구 `experiments/tools/lead_replay.py`(EXP-0095), 입력 = 기록된 시험 34개 중 무효 2개 제외 32개, 장애 실행 55건. 상세·한계는 EXP-0097.

| 항목 | 값 | 원시 경로 |
| --- | --- | --- |
| 기록된 승인 전이 | 16건, 승인자 전부 시험 하네스. 첫 발생 14건 전부 DB 풀 runbook: 사전 승인 도입 전 코드 5건, 승인 요구 변형 목록 9건 | `experiments/runs/p*/p*-logs/remediation.json` |
| 배포 목록 재생(A1) | 승인 0, 호출 2, 장애당 개입 0.0364, 자동 처리 41/55(0.7455), 오조치 0, 첫 발생 L3 29/31(전부 선언) | `docs/evidence/2026-12-09/first-occurrence/replay-A1-declared-before.json` (로컬 보관, ADR-0082) |
| 선언 없는 목록 재생(A3 기준선) | 승인 28, 호출 2, 장애당 개입 0.5455, 자동 처리 13/55(0.2364), 오조치 0 | `replay-A3-undeclared-before.json`(로컬 보관, ADR-0082) |
| 첫 발생 승인의 구성(A3 기준선) | DB 풀 runbook 19건(근거 = 포화 신호), 제공자 지연 runbook 9건(근거 = 오류·timeout만, 적용 조건 없음) | `breakdown.txt` |
| 구조 조건 충족 runbook의 실제 실행 | DB 풀 26건(첫 발생 16·반복 10) 전부 VERIFIED | `recorded-outcomes.txt` |
| 포화 근거 없는 제공자 지연 runbook의 실제 실행 | 7건 중 VERIFIED 2건. 실패 5건 전부 되돌림 실행 후 호출 | 같은 파일 |

해석: 배포 설정(A1)의 첫 발생 승인은 이미 0건이고, 승인 지배는 사전 승인 도입 전 코드와 승인 요구 변형 목록의 결과. 남은 레버는 (1) 선언 없는 새 runbook, (2) 제공자 지연 같은 오류 근거 클래스.

## 요구사항

- 배포 설정(운영자 선언 3종)의 첫 발생 동작 불변(A1 전후 동일)
- 운영자가 `requires_approval = true`로 명시한 runbook은 항상 L2(A2 전후 동일)
- 선언 없는 runbook의 첫 발생 승인 감소, 같은 입력의 오조치(wrong auto action) 비증가, 사람 호출 비증가
- 안전 불변식 유지: 확인 실패 = 되돌림 + 호출 + 같은 서명·정의의 다음 발생 L2, 정확한 복원 불가 조치(HTTP 호출 등)는 첫 발생 자동 실행 금지
- 규칙·알고리즘으로 풀리는 판단은 일반 코드 (R5)

## 단계 검토

단계는 낮은 쪽부터(R13). 각 단계는 재생에서 같은 입력으로 비교.

| 항목 | 내용 |
| --- | --- |
| 현재 단계 | 규칙 기반 자율도 정책(L0 규칙 단계, `tech-adoption.md` 단계표에 자율도 항목 없음): 근거 신뢰도 상한 + 운영자 선언 사전 승인 + 반복·VERIFIED 이력 |
| 하위 대안 1: 첫 발생 L2 유지(변경 없음) | 선언 없는 runbook 기준 승인 28, 장애당 개입 0.5455, 자동 처리율 0.2364(A3 기준선). 새 runbook마다 선언 비용. 한계 확인, 기준선으로 유지 |
| 하위 대안 2: 운영자 선언만 확대 | 사람 판단 1회로 L3 부여. 구조 점검 없음: 선언된 제공자 지연 runbook은 적용 조건 없고 실제 확인 성공 2/7. 선언은 유지하되 선언 부재 시 대체 경로로 구조 점검 추가 |
| 단계 1 (채택, 구조): 되돌림 가능 + 서비스 범위 + 적용 조건 + SSM 값 정확 복원 + 확인 대상 신호 1개 이상 | 선언 사전 승인(ADR 없음, EXP-0020)의 조건보다 엄격(적용 조건·정확 복원 추가)한 부분집합. HTTP 조치는 제외(위험 분류 = 상태 복원 가능성). 구조만 적용한 재생(A3 구조만)에서 승인 28 → 9, 오조치 0 |
| 단계 2 (채택, 구조 + 근거 보강): 단계 1 + 대표 서명 포화 근거 | 오류·지연 근거만이면 호출 측 오류와 구분 불가(USE 순서, ADR-0070) → L2. 기록 입력에서 단계 1과 결과 동일(근거 보강이 작동한 입력 0건): 비용 관측 0, 효과는 단위 시험으로만 확인. 비용 상한 = 제공자 지연 첫 발생 승인 9건 |
| 단계 3 (보류): 근거 보강 완화(오류 등급 서명 2건 이상) | 제공자 지연 실제 확인 성공 2/7, 첫 발생 1/4(낮은 성공률). 완화 근거 표본 부족 |
| 동급 대체: 승인 시간 초과 시 자동 승인(notify-and-proceed) | 기각. 무응답이 승인으로 바뀌어 fail-safe(시간 초과 → PAGED)가 fail-open으로 반전. 사람 개입은 줄지만 승인 의미 소실 |
| 동급 대체: runbook별 위험 점수(학습) | 보류. runbook 3종·장애 55건으로 가중치 학습·검증 불가 |
| 동급 대체: 단계 1 조건을 선언 포함 전 runbook에 강제(선언 폐지) | 기각. 선언 제공자 지연 runbook(`check` 없음)이 구조 조건 미충족으로 L3 → L2 회귀(A3 기준선의 제공자 첫 발생 승인 9건) |
| 상위: 점진 롤아웃(인스턴스 1개 → 전체), LLM 위험 판정 | 미해당. 단일 호스트 Compose, 인스턴스 단위 조치 없음, 규칙으로 완결(R5) |
| 상향 조건 | 같은 runbook 종류의 실제 첫 발생 실행이 누적되어 (가정 기준값) 실행 10건 이상·확인 성공 90% 이상이면 단계 3 재검토. 구조적 L3에서 오조치 1건이라도 관측되면 단계 1로 복귀·재설계 |

## 기술 후보

| 후보 | 장점 | 단점 | 측정 결과 |
| --- | --- | --- | --- |
| **구조적 사전 승인(단계 1·2, 채택)** | 선언 부담 제거, 구조·근거 점검, 선언 3종 동작 불변 | 구조 조건 상수(서비스 범위·SSM 값 복원)와 포화 근거 등급 의존 | A3 승인 28 → 9, 장애당 개입 0.5455 → 0.2, 자동 13 → 33, 오조치 0 → 0, 호출 2 → 2 |
| 첫 발생 L2 유지 | 위험 0 | 새 runbook마다 사람 승인 | A3 기준선 |
| 운영자 선언 확대 | 구현 0 | 구조 점검 없음, 선언 누락·과잉 | 제공자 지연 선언 runbook 실제 확인 성공 2/7 |
| 승인 시간 초과 자동 승인 | 개입 감소 | fail-open | 미측정(기각) |
| 위험 점수 학습 | 세밀 | 표본 부족, 설명 난도 | 미측정(보류) |

참고 출처(조건 설계의 외부 선례):

- Atlassian Jira Service Management(ITIL 변경 유형): Standard change = "low-risk, pre-authorized changes that are well understood and fully documented, and can be implemented without needing additional review" — 사전 승인 변경의 조건(저위험·충분한 문서화) <https://support.atlassian.com/jira-service-management-cloud/docs/what-are-changes/>
- AWS Systems Manager Automation `aws:approve`: 승인 단계는 runbook 안에 명시하는 선택 단계이며 기본 타임아웃 7일 — 승인은 단계별 선택 조건 <https://docs.aws.amazon.com/systems-manager/latest/userguide/automation-action-approve.html>
- AWS Systems Manager Change Manager 승인 수준: 변경 템플릿마다 승인 수준·승인자를 지정, 반려 1건이면 runbook 실행 차단 — 승인 정책을 템플릿 속성으로 선언 <https://docs.aws.amazon.com/systems-manager/latest/userguide/cm-approvals-templates.html>
- Argo Rollouts: 분석 실패 시 자동 중단 후 stable 버전으로 복귀("either automatically via a failed canary analysis, or manually by a user, the Rollout will fall back to the stable version") — 확인 실패 시 자동 복원이 무승인 실행의 전제 <https://argoproj.github.io/argo-rollouts/getting-started>
- Google SRE Book, Automation at Google: 자동화는 멱등 수정과 실패 시 자동 중단·호출이 전제, "대부분 추상은 스스로 멈추고 사람 개입을 호출" — 확인 실패 호출 경로 유지 <https://sre.google/sre-book/automation-at-google/>

## 선정 이유

- 구조적 사전 승인은 EXP-0020 선언 사전 승인의 조건(되돌림 가능·서비스 범위)에 적용 조건·정확 복원·확인 대상·포화 근거를 더한 엄격한 부분집합. 구조적 L3가 되는 입력은 선언했어도 L3이므로, 안전 근거는 같은 runbook의 기록된 실제 실행(L2 승인 후 실행 포함 DB 풀 26건 전부 VERIFIED, 오조치 0)
- `requires_approval`을 3상태(`true` 명시 요구 / `false` 선언 / 미지정 = 구조 판단)로 바꾸고 명시 `true`를 구조보다 우선시켜 운영자가 승인을 요구할 권한 유지. 배포 목록 3종은 `false` 선언이라 불변
- 오류 근거만 있는 첫 발생은 L2 유지: 호출 측 오류와 구분 불가(ADR-0070의 USE 순서), 기록된 실제 확인 성공률 2/7
- 확인 실패 시 되돌림·호출·L2 회귀는 등급과 무관한 기존 코드 경로: 실제 실행 뒤 PAGED 5건 전부 되돌림 선행(`recorded-outcomes.txt`)
- 상태 `accepted` (2026-12-09 실주입 1회 검증, EXP-0100): 승인 선언 없는 runbook에서 첫 DB 풀 고갈은 L3 VERIFIED(사람 개입 0), 첫 provider 지연은 L2(승인 1건)로 유지. 재생 가정 3건 포함, 포화 증거 요건의 작동 입력은 실기록에서 0건(단위 시험 범위). 배포 설정 동작 불변(A1·A2 전후 동일)

## 도입 결과

같은 입력(기록된 시험 32개·장애 55건)을 기준선 소스(`03108d8`)와 변경 후 소스로 재생. 조치 결과는 기록된 실제 실행 결과를 우선 사용하고, 없으면 정답 서비스 조치 = VERIFIED 가정. 전체 지표·분할·민감도는 EXP-0097.

| 지표 | A1 배포 목록 전→후 | A2 명시 `true` 전→후 | A3 선언 없음 전 | A3 선언 없음 후 |
| --- | --- | --- | --- | --- |
| 첫 발생 승인 | 0 → 0 | 19 → 19 | 28 | 9 |
| 사람 호출 | 2 → 2 | 10 → 10 | 2 | 2 |
| 장애당 사람 개입 | 0.0364 → 0.0364 | 0.5273 → 0.5273 | 0.5455 | 0.2 |
| 자동 처리 | 41 → 41 | 14 → 14 | 13 (0.2364) | 33 (0.6) |
| 오조치 | 0 → 0 | 0 → 0 | 0 | 0 |
| 사람 호출 정밀도 대용 | 1.0 → 1.0 | 1.0 → 1.0 | 1.0 | 1.0 |
| MTTR 대용 중앙값(승인 대기 30.9 s 가정 보정) | 120.8 s → 120.8 s | 137.4 s → 137.4 s | 147.4 s | 120.8 s |

| 분할 | 규칙 | 장애 수 | 장애당 개입 A3 전 → 후 | 자동 처리 A3 전 → 후 |
| --- | --- | --- | --- | --- |
| 개발 | 실행 날짜 ≤ 20261202 (p9~p18d) | 40 | 0.425 → 0.15 | 13 → 25 |
| 보류 | 20261207 (p19c~p28o, 무효 p19·p19b 제외) | 15 | 0.8667 → 0.3333 | 0 → 8 |
| 보류, 열람 제외 | 위에서 `r-20261207-37e8`·`r-20261207-462b` 제외 | 13 | 0.8462 → 0.3846 | 0 → 6 |

- 변경 영향 장애 20건(개발 12·보류 8): 19건 DB 풀 첫 발생 L2 → L3(구조 조건 충족 + 포화 근거), 1건은 승인 대기가 앞 장애 활동 시각을 늘려 기준선에서만 계획 소실
- 구조·근거 조건 충족 계획 19건 전부 VERIFIED(실제 실행 결과 16건, 가정 3건). 오조치 0, 정답 대표 44/44
- 남은 첫 발생 승인 9건 전부 제공자 지연(적용 조건 없음·오류 근거만)
- 단위 시험: `tests/test_remediation.py` 구조 조건 행렬 6, 정책 행렬 6, 실행기 시나리오(첫 발생 L3·확인 실패 되돌림 후 L2 회귀·정의 변경 L2·포화 근거 없음 L2·HTTP 조치 L2·명시 `true` L2) 및 기록 알림 fixture 시험 `tests/test_first_occurrence.py` 3건 통과. intelligence 전체 541건 통과(통합 57건 제외)
- 원시 결과: `docs/evidence/2026-12-09/first-occurrence/`

## 트레이드오프

- `Runbook.requires_approval` 기본값이 `true`에서 미지정(`None`)으로 변경: 선언 없는 runbook의 의미가 "항상 L2"에서 "구조·근거 충족 시 L3"로 변경. 정의 지문 페이로드의 `requires_approval` 값이 바뀌어 미지정 runbook은 도입 시 지문이 바뀌고 이력 불일치 → 첫 실행 L2. 배포 목록 3종은 명시 `false`라 지문 불변
- 구조 조건·포화 근거 등급 상수 의존. 상수 변경 시 구조적 L3 범위 변경
- 구조적 L3로 승인 없이 실행된 조치가 확인 시간(`verify_seconds`) 동안 시스템에 반영된 채 확인 실패 시 되돌림. 승인자가 오진단을 반려했을 가능성은 사라짐(기록의 승인자가 시험 하네스라 반려율 측정 불가)
- 제공자 지연 같은 오류 근거 클래스는 구조 조건을 맞춰도 L2 유지: 선언(`false`)이 유일한 경로
- 전이 `PROPOSED` 상세에 `preapproval`(`declared`·`derived`·`null`) 필드 추가: 용도 = 감사·평가, 계약·스키마 변경 0(자유 형식 상세)

## 남은 한계

- 재생 가정: 조치 결과(구조적 L3 19건 중 3건), 승인 대기 = 시험 하네스 고정 지연, 근거 trace 경로 = 진입 서비스, 대표 일치 53/55(EXP-0095)
- 선언 없는 runbook이 배포 목록에 없어 A3는 가정 팔: 구조적 사전 승인(`derived`) 실행 0건, 실스택 장애 주입 미실시(후속 wave)
- 오조치 0건의 통계 한계: 95% 상한 약 6.8%(계획 44건, 독립 가정). 구조 조건 충족 표본은 DB 풀 runbook 2종 한정
- 근거 보강 조건이 결과를 바꾸는 기록 입력 0건: 안전 이득 미측정
- 보류 집합은 근거 분포 열람 후 규칙 확정: 비열람 검증 아님. 무효 시험 p19·p19b는 EXP-0032 문서 근거로 제외, 포함 민감도 병기(승인 30 → 9)
- 사람 승인자의 반려·지연 행태 미측정. MTTR 대용 차이는 승인 대기 가정치의 산술 결과
- `make kpi` 17/569 재집계 미실시(Docker·DB 미가동), Incident 단위 합산이라 장애 단위 지표와 비교 불가
- 후속: `intelligence/README.md` 자율도 서술, `intelligence/runbooks/testbed.toml` 머리 주석의 `requires_approval` 의미(3상태)를 문서 소유자가 반영. 실스택 검증 후 `accepted` 전환 검토

## 재현 조건

```bash
# DB·Docker·Ollama 불필요. 원시 데이터 experiments/runs/p*/ 필요 (git 제외)
docs/evidence/2026-12-09/first-occurrence/reproduce.sh
cat docs/evidence/2026-12-09/first-occurrence/compare-A3-undeclared.txt
cd intelligence && uv run --locked ruff check . && uv run --locked ruff format --check . && uv run --locked pytest -q
```

- 기준선 소스: `docs/evidence/2026-12-09/first-occurrence/before-source-commit.txt`의 커밋(`git archive`로 추출해 `PYTHONPATH` 지정)
- 팔 설정: `--runbooks`(A2 = `intelligence/runbooks/testbed-approval.toml`), `--approval-flag unset`(A3), `--saturation-evidence -1`(구조만 절제), `--exclude-trial p19 p19b`(무효 시험)
- 실스택 검증 전환 조건: 선언 없는 runbook 1종으로 첫 발생 S03을 L3 실행·VERIFIED, 오류 근거만 있는 장애(제공자 지연)가 L2로 남는 것, 오조치 0 확인

## 실주입 검증 (2026-12-09, EXP-0100)

| 장애 | 실행 | runbook | 수준 | 상태 | 사람 개입 | MTTR |
| --- | --- | --- | --- | --- | --- | --- |
| DB 커넥션 점유 | `r-20261209-9212` | `raise-db-pool-size` | L3 | VERIFIED (SIGNALS_NORMAL) | 0 | 97.3 s |
| provider 응답 지연 | `r-20261209-b90d` | `raise-provider-timeout-chain` | L2 | VERIFIED (승인 1건) | 1 | 187.6 s (실험기 해제 후 확인, MTTR 무효 플래그) |

- 잘못된 자동 조치 0건, 자동 처리 1/2
- 첫 발생 DB 점유 반복 3회(`p30`~`p32`): 전부 L3 VERIFIED, 개입 0, 유효 MTTR 94.0·96.9·106.4 s (EXP-0100)
- 원시: `docs/evidence/2026-12-09/first-occurrence-live/p29.json`
- 한계: provider 지연 첫 발생 N=1, DB 점유 첫 발생 N=4, 승인 선언 없는 runbook 파일은 `testbed.toml`에서 `requires_approval` 행 제거본
