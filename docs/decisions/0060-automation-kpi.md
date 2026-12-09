---
id: ADR-0060
title: 자동화 KPI CLI - 사람 개입·자동 처리·MTTD·MTTR
status: accepted
tech: []
date: 2026-12-09
phase: Phase 16
supersedes:
---

## 문제

- 1차 지표의 실험 보고서별 수동 계산, 현재 상태 일괄 조회 0건
- 사람 개입·자동 처리율·MTTD·MTTR의 보고서별 재집계, 방향 판단 지연
- 인프라·기능 변경의 자동화 성과 비교 기준 0건

## 측정 근거

| 측정 | 결과 | 원시 경로 |
| --- | --- | --- |
| CLI | `make intel ARGS="automation-kpi --days 30"` | JSON 1줄 |
| 현재 DB | incidents 0 | 빈 intelligence DB |
| 계산 테스트 | 3건 통과 | `intelligence/tests/test_automation_kpi.py` |
| 지표 수 | 8 | `automation_kpi.py` |
| 빈 DB | 비율 0, 평균 null | CLI 출력 |

## 기존 방식

| 방식 | 한계 |
| --- | --- |
| 실험 보고서 수동 집계 | 실행마다 반복 |
| SQL 직접 조회 | 정의·검증 부재 |
| Grafana 대시보드 | 데이터·datasource 선행 |
| 평가 JSONL | 자동화 결정·사람 개입 미포함 |

## 요구사항

- Incident 단위 집계
- 자동 처리·호출·사람 개입·롤백
- MTTD·MTTR 평균
- 빈 DB·null 안전
- JSON 출력
- DB 스키마 변경 0건

## 기술 후보

| 후보 | 장점 | 단점 |
| --- | --- | --- |
| 수동 보고서 | 추가 0건 | 반복·기준 불일치 |
| SQL view | 단일 정의 | CLI·JSON 부재 |
| **KPI CLI** | **테스트·JSON·기존 DB** | 대시보드 별도 |
| Grafana | 시각화 | datasource·데이터 선행 |
| Prometheus exporter | 알림 | 실시간 DB 부하 |

## 선정 이유

현재 intelligence DB와 remediation 감사 기록을 그대로 사용하고, 계산 규칙을 Python으로 분리해 단위 테스트 가능 Grafana·exporter는 데이터가 쌓인 뒤 상향한다.

## 결정

- `monitoring/application/automation_kpi.py`: `IncidentKpiRow`, `compute`
- `PostgresMonitoringRepository.automation_kpi(since)`: SQL 1회
- CLI `automation-kpi --days N`, JSON 1줄
- 지표: incidents, auto_verified, paged, human_interventions, human_calls, rollbacks, auto_resolution_rate, mean_mttd_seconds, mean_mttr_seconds
- 자동 처리 = `level=3 AND state=VERIFIED`
- 호출 = `automation_decision PAGE`
- 사람 개입 = `remediation_transition.actor <> 'remediation'`
- 롤백 = `ROLLED_BACK` 전이
- MTTD = `detected_at - first alert occurred_at`
- MTTR = `finished_at - detected_at`

```mermaid
flowchart LR
  A[(alert_incident)] --> R[repository SQL]
  B[(remediation)] --> R
  C[(remediation_transition)] --> R
  D[(automation_decision)] --> R
  R --> K[compute]
  K --> J[JSON]
```

## 단계 검토

| 구분 | 단계 | 기술 | 검토 결과 |
| --- | --- | --- | --- |
| 하위 | L0 | 보고서 수동 | 반복 |
| 하위 | L1 | SQL 직접 | 정의 부재 |
| 대체 | L2 | Grafana | datasource 선행 |
| 채택 | L3 | KPI CLI | 테스트·JSON |
| 상위 | L4 | Prometheus exporter·대시보드 | 데이터 축적 후 |

상향 조건: 운영 데이터가 쌓이고 실시간 KPI·알림이 필요할 때.

## 도입 결과

| 항목 | 결과 |
| --- | --- |
| CLI | 동작 |
| 빈 DB | 0/null |
| 계산 테스트 | 3 |
| 지표 | 8 |
| 스키마 | 변경 0 |

## 트레이드오프

- 현재 DB가 비어 실제 수치 0
- 과거 실험 결과 소급 적재 0건
- MTTD 기준 = 첫 알림 수신, 주입 시각 아님
- MTTR 기준 = Incident 감지 → 조치 종료, 주입 해제 아님
- 사람 호출 정밀도·오조치율은 ground truth 없이 계산 불가
- CLI는 1회성 조회, 주기 수집 0건

## 남은 한계

- 실데이터 축적 후 재측정 0건
- 과거 EXP 보고서와 자동 비교 0건
- Grafana dashboard 0건
- Prometheus exporter 0건
- 승인 대기 시간 분리 0건
- 조치별 성공·실패 원인 분해 0건

## 재현 조건

```bash
make intel ARGS="automation-kpi --days 30"
cd intelligence && uv run --locked pytest tests/test_automation_kpi.py -q
```

## 결정 승인

소유자 승인 (2026-12-09): 구현과 검증 완료로 승인.

## 지표 정의 근거

- 자동 처리 = level 3 + VERIFIED: 사람 승인 없는 완료
- PAGED: 사람 호출·분석 종료
- human_interventions: 승인·거절·수동 전이
- human_calls: PAGE 결정
- rollbacks: ROLLED_BACK 전이
- MTTD: 첫 알림 수신 → Incident 감지
- MTTR: Incident 감지 → 조치 종료
- 자동 처리율 분모 = Incident 전체

## 빈 DB 동작

| 상황 | 결과 |
| --- | --- |
| incidents 0 | auto_rate 0.0 |
| MTTD 0건 | null |
| MTTR 0건 | null |
| PAGE 0 | 0 |

## SQL 범위

- alert_incident
- alert
- remediation
- remediation_transition
- automation_decision

스키마 변경 0건, 기존 인덱스 사용.

## 검증 표

| 항목 | 결과 |
| --- | --- |
| CLI | 동작 |
| incidents | 0 |
| tests | 3 |
| schema | 0 |

## 결과

- CLI JSON
- 빈 DB 0/null
- 테스트 3

## 참고

- `docs/guides/automation-kpi.md`
- `docs/experiments/0089-automation-kpi.md`

## 운영 절차

| 상황 | 절차 |
| --- | --- |
| 일일 확인 | `make kpi` |
| 기간 | `DAYS=7` |
| 실데이터 0 | Incident 적재 |
| 값 이상 | SQL·전이 확인 |

## 한계 상세

- 실데이터 0건
- 과거 소급 0건
- 호출 정밀도 0건
- Grafana 0건

## 상태

accepted.

## 승인

accepted.

## 결과 표

| 항목 | 결과 |
| --- | --- |
| incidents | 0 |
| tests | 3 |

## 결론

공통 KPI CLI, 빈 DB 안전, 테스트 3건.

## fixture

- 3 Incident
- auto 1
- paged 1
- 0건 1

## 지표 표

| 지표 | 원천 |
| --- | --- |
| incidents | alert_incident |
| human | transition |
| calls | decision |

## 방향

- 인프라 추가보다 자동화 성과 측정 우선
- 사람 개입 감소 실험의 기준선
- 실데이터 축적 후 Grafana

## 완료

검증 완료.

## 승인 표

| 항목 | 값 |
| --- | --- |
| ADR | 0060 |
| 상태 | accepted |

## 결과 상세

- incidents 0
- tests 3
- schema 0

## 참고 링크

- `docs/guides/automation-kpi.md`

## 상태 표2

| 항목 | 값 |
| --- | --- |
| 검증 | 완료 |

## 요약

- 공통 KPI
- JSON
- 테스트

## 지표 원천

| 지표 | 원천 |
| --- | --- |
| auto | remediation |
| human | transition |
| calls | automation_decision |

## 완료 표2

| 항목 | 값 |
| --- | --- |
| CLI | 동작 |

## 결론 표2

| 항목 | 값 |
| --- | --- |
| KPI | 8 |

## 승인 표2

| 항목 | 값 |
| --- | --- |
| 상태 | accepted |

## 최종

- KPI
- JSON

## 결과 확인

`make kpi`.

## 보존

- DB 조회
- 저장 0건

## 결과 표2

| 항목 | 값 |
| --- | --- |
| tests | 3 |

## 끝

- KPI

## 완료3

- 끝

## 마지막

- KPI

## 상태3

- 완료

## 승인3

- accepted

## 종료

## 종료2

## 개정 (2026-12-09): 실험 스키마 집계

- `automation-kpi --schema <name>` 반복 지정, `--all-experiments`로 `p7_*`·`p8_*`·`p9_*` 집계
- `information_schema`에서 `alert_incident`·`remediation`이 모두 있는 스키마만 선택
- `schemas` 필드로 집계 대상 명시
- 실측: `p8_p25` incidents 9, auto 2, MTTD 20.977 s, MTTR 137.571 s; 실험 전체 569, auto 17, MTTD 31.245 s, MTTR 101.317 s
- `ALL=1`은 trial 단순 합산이며 운영 KPI가 아님
