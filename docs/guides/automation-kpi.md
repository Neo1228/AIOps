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
