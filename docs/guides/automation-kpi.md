# 자동화 KPI

Incident Intelligence의 자동화 성과를 PostgreSQL에서 집계한다. 근거: ADR-0060, ADR-0065.

## 실행

```bash
# public 스키마 (운영 기본)
make kpi DAYS=30

# 실험 스키마 1개
make kpi DAYS=3650 SCHEMA=p8_p25

# 실험 스키마 여러 개
make kpi DAYS=3650 SCHEMAS="p8_p24 p8_p25"

# p7_·p8_·p9_ 스키마 전체
make kpi DAYS=3650 ALL=1
```

출력은 JSON 1줄. `schemas` 필드에 집계 대상 스키마 목록이 포함된다.

## 지표

| 지표 | 정의 |
| --- | --- |
| `incidents` | 최근 N일 `alert_incident` 수 |
| `auto_verified` | level=3 VERIFIED |
| `paged` | state=PAGED |
| `human_interventions` | actor가 `remediation`이 아닌 전이 수 |
| `human_calls` | TRIAGE PAGE 결정 수 |
| `rollbacks` | ROLLED_BACK 전이 수 |
| `auto_resolution_rate` | auto_verified / incidents |
| `mean_mttd_seconds` | detected_at − 첫 알림 occurred_at 평균 |
| `mean_mttr_seconds` | finished_at − detected_at 평균 |

## 실측

| 범위 | incidents | auto | paged | human | MTTD | MTTR | auto rate |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `p8_p25` | 9 | 2 | 0 | 0 | 20.977 s | 137.571 s | 0.2222 |
| p7·p8·p9 전체 | 569 | 17 | 20 | 17 | 31.245 s | 101.317 s | 0.0299 |

재현:

```bash
make kpi DAYS=3650 SCHEMA=p8_p25
make kpi DAYS=3650 ALL=1
```

## 해석 규칙

- public 스키마가 비어 있으면 `incidents=0`, 비율 `0`, 평균 `null`
- 실험은 trial마다 별도 스키마(`p7_*`, `p8_*`, `p9_*`)를 사용
- `ALL=1`은 trial을 합산하므로 **운영 KPI가 아니라 실험 표본 집계**
- MTTD: 첫 알림 기준, 주입 시각과 구분
- MTTR: Incident 감지 → 조치 종료, 주입 해제 기준과 구분
- `human_calls`는 TRIAGE PAGE 결정 수, `paged`는 최종 상태. 정의가 다르므로 둘의 합산 금지
- 사람 호출 정밀도·오조치율: ground truth와 별도 계산

## 한계

- 승인 대기·실행 시간 분리 0건
- Grafana·Prometheus exporter 0건
- trial별 가중치·중복 제거 0건 (`ALL=1` 단순 합산)
- 과거 실험 보고서 소급 비교 0건

## fixture와 실데이터 구분

- 단위 fixture: 계산 규칙 검증용, 실제 운영 수치 아님
- `p8_p25`: Phase 8 실험 trial 1개 실데이터
- `ALL=1`: 실험 스키마 전체 단순 합산, 운영 KPI 아님

## 채팅 에이전트 조회 (ADR-0069)

`intelligence-api`(읽기 전용, 127.0.0.1:8093)와 tool-runtime 도구 3종이 같은 집계를 채팅 에이전트에 제공한다.

| 도구 | API | 내용 |
| --- | --- | --- |
| `incident_list` | `GET /v1/incidents` | 최근 Incident와 처리 결과(`AUTO_REMEDIATED`·`REMEDIATED_WITH_APPROVAL`·`HUMAN_REQUIRED`·`AUTO_CLOSED`·`CORRELATED`), `capture_evidence` 인자와 Grafana 링크 |
| `incident_detail` | `GET /v1/incidents/{id}` | 알림, TRIAGE 결정, 조치 상태 전이 타임라인(사람 개입 `human` 표시) |
| `automation_kpi` | `GET /v1/kpi` | 이 문서의 지표와 `make kpi`와 같은 값 |

- `make kpi` 대비 일치 확인: EXP-0094 (전 실험 스키마 569건, `p8_p25` 9건 모두 일치)
- 응답의 `scope`: `operational`(`public`), `experiment_sample`(단일 실험 스키마), `experiment_sample_all`(`ALL=1`과 같은 합산). 실험 값을 운영 KPI로 인용 금지
- `not_computed`: 사람 호출 정밀도, 오조치율은 정답 데이터가 필요해 API 계산 대상 아님
- 재현: `docs/evidence/2026-12-09/incident-bridge/call-tool.sh automation_kpi '{"schema":"p8_p25","days":3650}'`

## 2026-12-10 복구

- 2026-12-10 15:33:47 KST Docker 상태 일괄 삭제로 위 실측(569건) 스키마가 소실. 호스트 시험 내보내기에서 36개 스키마를 재적재(ADR-0077, EXP-0103)
- 복원 뒤 `ALL=1`: incidents 507, auto_verified 19, paged 15, human_interventions 15, rollbacks 5, MTTD 27.984 s, MTTR 107.987 s. 소실 전 목록 32개만: 468 / 15 / 15 / 14 / 5 / 28.514 s / 110.698 s
- 소실 전 569건과 복원된 소실 전 목록 32개 스키마의 468건 차이: Incident 101건(569 중 17.8%). 실제 영구 손실 건수 미확인. 복원 목록에 없는 스키마 14개(`p8_p11`, `p8_p13c`, `p8_p13d`, `p8_p22`, `p8_p26`, `p8_p26b`, `p8_p26e`, `p8_p26g`, `p8_p27`, `p8_p28l2`, `p8_p28l5`, `p8_trial1`~`p8_trial3`)와 이름 미상 2개. 원시: `docs/evidence/2026-12-10/schema-restore/`. 위 실측표의 569건 행은 소실 전 값이고 현재 DB에서 재현 불가
- `p8_p25`는 9개 지표 전부 소실 전과 일치
- 복원 스키마의 판정(`root_cause`)·이벤트 본문·근거 0건

재현:

```bash
make kpi DAYS=3650 ALL=1
```

원시: `docs/evidence/2026-12-10/schema-restore/`
