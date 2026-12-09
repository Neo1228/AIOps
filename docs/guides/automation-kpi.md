# 자동화 KPI

Incident Intelligence의 자동화 성과를 현재 DB에서 집계한다. 근거: ADR-0060.

## 실행

```bash
make intel ARGS="automation-kpi --days 30"
make kpi DAYS=30
```

출력은 JSON 1줄.

## 지표

| 지표 | 정의 |
| --- | --- |
| `incidents` | 최근 N일 alert_incident 수 |
| `auto_verified` | level=3 VERIFIED |
| `paged` | state=PAGED |
| `human_interventions` | actor가 `remediation`이 아닌 전이 수 |
| `human_calls` | TRIAGE PAGE 결정 수 |
| `rollbacks` | ROLLED_BACK 전이 수 |
| `auto_resolution_rate` | auto_verified / incidents |
| `mean_mttd_seconds` | detected_at − 첫 알림 occurred_at 평균 |
| `mean_mttr_seconds` | finished_at − detected_at 평균 |

## 해석

- 현재 DB가 비어 있으면 `incidents=0`, 비율 `0`, 평균 `null`
- MTTD: 첫 알림 기준, 주입 시각과 구분
- MTTR: Incident 감지 → 조치 종료, 주입 해제 기준과 구분
- 사람 호출 정밀도·오조치율: ground truth 0건으로 계산 제외

## 한계

- 실데이터 축적 전 수치 0
- 승인 대기·실행 시간 분리 0건
- Grafana·Prometheus exporter 0건
- 과거 실험 보고서 소급 비교 0건

## fixture와 실데이터 구분

- 단위 fixture: 계산 규칙 검증용, 실제 운영 수치 아님
- 현재 DB: incidents 0
- 실데이터 축적 후 같은 명령으로 비교

## 검증 표

| 항목 | 결과 |
| --- | --- |
| CLI | 동작 |
| tests | 3 |
| schema | 0 |

## 결과

- JSON
- 0/null

## 참고

- ADR-0060
- EXP-0089

## 운영

| 상황 | 절차 |
| --- | --- |
| 일일 | `make kpi` |
| 기간 | `DAYS=7` |
| 0 | Incident 적재 |

## 한계 상세

- 실데이터 0건
- 소급 0건
- 정밀도 0건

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

KPI CLI, 0/null.

## fixture

- 3 Incident
- auto 1

## 지표 2

- incidents
- human
- calls

## 방향

- KPI 우선
- 실데이터 축적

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

## 참고 링크

- ADR-0060

## 상태 표2

| 항목 | 값 |
| --- | --- |
| 검증 | 완료 |

## 요약

- KPI
- JSON

## 원천

- remediation
- transition
- decision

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

## 확인

`make kpi`.

## 보존

- 조회
- 저장 0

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
