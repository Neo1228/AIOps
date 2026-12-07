# EXP-0031: 승인 대기 경로 — 지연 30초 포함 MTTR과 측정 오염 가드

- 날짜: 2026-12-02
- Phase / 작업: Phase 17 (이슈 #173)
- 관련 ADR: ADR-0015
- 도구 변경: `remediation_trial.evaluate` 유효성 플래그

## 질문

- L2 승인 경로에서 승인 지연이 MTTR에 얼마나 더해지는가
- 승인 지연으로 확인 완료가 실험기 해제 이후로 밀리면 어떻게 표시되는가
- 잔여 신호·중복 Incident가 섞인 시험을 도구가 자동으로 표시하는가

## 조건

| 항목 | 값 |
| --- | --- |
| 장애 | S10 `config.parameter` 풀 10→2 + 점유 2 |
| runbook | 시험 전용 `intelligence/runbooks/testbed-approval.toml` (사전 승인 해제, `requires_approval = true`) |
| 승인 지연 | 30초 (`--approval-delay-seconds 30`) |
| 장애 단계 | baseline 20 · inject 10 · hold 300 · remove 10 · recover 20 s, 1 RPS |
| 잔여 신호 제거 | 스택 활동 후 240초 대기, 모델 예열 3회 |
| 실행 | S10 `r-20261202-308f` 1회(05:19~05:27 UTC), 종료 코드 0 |

## 결과

| 시각 | 사건 |
| --- | --- |
| 05:19:31 | 주입 적용 |
| 05:20:05 | MTTD 34.4 s (Incident 귀속) |
| 05:20:35.9 | 승인 요청 |
| 05:21:06.8 | 승인 (지연 **30.9 s**) |
| 05:21:11.8 | 조치 실행(풀 2→10) |
| 05:21:54.8 | 확인 완료(VERIFIED, MTTR 143.3 s) |
| 05:24:41 | 실험기 해제 |

| 지표 | 값 |
| --- | --- |
| 승인 요청 → 승인 | 30.9 s |
| MTTR (시작 → 확인) | 143.3 s |
| 사람 개입 | 1 (승인) |
| 잘못된 자동 조치 | 0 |
| 유효성 플래그 | `multiple_incidents`, `incident_before_fault_start` |
| MTTR 유효 | 확인 완료(05:21:54) < 해제(05:24:41) → 유효 |

- 확인 완료 이후 05:25:34·05:26:23에 L1 자기 해소 확인 Incident 2건이 추가로 귀속됨 → `multiple_incidents`(3건)와 `incident_before_fault_start`(장애 시작 이전 onset 1건) 플래그. 실제 조치 MTTR 영향 0건.

### 선행 시험(무효, 가드로 표시)

| 시험 | 문제 | 표시 |
| --- | --- | --- |
| p18 (S03+S10, 지연 60·hold 150) | S03 확인 완료가 해제 이후(+182.7 s > +161 s). S10 확인 완료가 시작 이전 | `mttr_after_harness_removal`, `mttr_invalid_prestart`, `incident_before_fault_start` (S10) |
| p18b (S03, 지연 30·hold 300) | 장애 전 잔여 신호 Incident가 귀속, 확인 완료가 시작 이전 | `mttr_invalid_prestart`, `multiple_incidents`, `incident_before_fault_start` |
| p18c (S03) | 선행 지연 신호가 대표를 선점, 근거 부족으로 호출(승인 측정 불가) | `multiple_incidents`, `incident_before_fault_start` |

## 해석

- **승인 비용 실측**: 요청→승인 30.9초가 조치 시작 지연으로 반영. 확인 완료는 해제 167초 전으로 조치 효과 귀속 가능.
- **MTTR 비교는 제한적**: 사전 승인 S10(EXP-0029) MTTR 156.9·124.6초와 단순 차이를 승인 비용 해석 배제. 실행별 MTTD·지연 변동이 크고 사전 승인은 승인 대기 0건. 이번 시험의 고정 비용은 "요청→승인 30.9초"다.
- **측정 오염 가드**: 확인 완료가 해제 이후·시작 이전인 경우 MTTR 자동 비움 + 플래그 기록. 중복 Incident·장애 전 onset도 플래그 표시. 수동 제외 의존 배제.
- **잔여 신호**: S10 조치 후 LLM 대기열 지연이 L1 자기 해소 확인 Incident로 추가 귀속. 호출은 없었고 MTTR에는 영향 없으나, 장애당 Incident 집계 증가.

## 한계와 위협 요인

- 1회 실행. 승인 지연 30초 고정, 운영자 반응 분포 미측정.
- 사전 승인 L3와의 MTTR 차이를 승인 비용 분리 불가(실행 변동).
- 잔여 L1 Incident 2건은 장애 종료 후 발생. 원인(LLM 대기열 잔류) 확인은 trace 대조 필요.
- S03는 같은 조건에서 근거 부족으로 호출(p18c)돼 승인 측정에 실패. S10만 유효.

## 원시 데이터

- `experiments/runs/p18d/p18d.json`, 로그 `p18d-logs/{watch,work,load,approvals}.log`, 내보내기 `export.json`·`remediation.json`
- 무효 시험: `experiments/runs/p18/`, `p18b/`, `p18c/` (JSON·로그 보존)
- DB 스키마: `p8_p18d`
- 시험 카탈로그: `intelligence/runbooks/testbed-approval.toml`

## 재현 명령

```bash
make up && make llm-up && make exp-preflight
caffeinate -dimsu uv run --project intelligence python experiments/tools/remediation_trial.py --name p18d \
  --scenario evaluation/scenarios/S10-config-change.toml \
  --runbooks intelligence/runbooks/testbed-approval.toml \
  --approval-delay-seconds 30 --hold-seconds 300 \
  --quiet-seconds 90 --gap-seconds 60 \
  --traces-dir infra/otel/output --out experiments/runs/p18d/p18d.json
```
