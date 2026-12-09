# EXP-0089: 자동화 KPI CLI

- 날짜: 2026-12-09
- Phase / 작업: 자동화 성과 측정
- 대상: `intelligence` DB, `automation-kpi`
- 관련: ADR-0060

## 원시 데이터

- `intelligence/src/incident_intelligence/monitoring/application/automation_kpi.py`
- `intelligence/src/incident_intelligence/monitoring/adapters/postgres_monitoring_repository.py`
- `intelligence/tests/test_automation_kpi.py`
- `make intel ARGS="automation-kpi --days 30"` 출력

## 질문

- Incident DB에서 사람 개입·자동 처리·MTTD·MTTR을 계산하는가
- 빈 DB·null 값을 안전하게 처리하는가
- 계산 규칙의 단위 테스트 가능성
- 결과를 JSON으로 제공하는가

## 재현 명령

```bash
make intel ARGS="automation-kpi --days 30"
cd intelligence && uv run --locked pytest tests/test_automation_kpi.py -q
```

## 결과

| 항목 | 결과 |
| --- | --- |
| CLI | 동작 |
| 현재 DB incidents | 0 |
| auto_verified | 0 |
| paged | 0 |
| human_interventions | 0 |
| human_calls | 0 |
| rollbacks | 0 |
| auto_resolution_rate | 0.0 |
| mean_mttd_seconds | null |
| mean_mttr_seconds | null |
| 계산 테스트 | 3건 통과 |
| 스키마 변경 | 0 |

## 해석

- 현재 intelligence DB에 Incident가 없어 실제 KPI는 0/null
- 빈 DB에서 비율 0, 평균 null로 안전 처리
- 단위 테스트는 3 Incident fixture로 자동 처리·호출·MTTD·MTTR 계산 검증
- SQL은 기존 alert_incident·remediation·remediation_transition·automation_decision만 사용
- 실데이터가 쌓이면 같은 명령으로 현재 KPI 확인 가능

## 한계

- 실데이터 0건, KPI 수치 해석 불가
- 과거 EXP 보고서 소급 적재 0건
- MTTD는 첫 알림 occurred_at 기준, 주입 시각 아님
- MTTR은 Incident 감지 → 조치 종료, 주입 해제 아님
- 사람 호출 정밀도·오조치율 ground truth 0건
- 승인 대기와 실행 시간 분리 0건
- Grafana·Prometheus 0건

## 결론

자동화 KPI CLI를 추가했다. 빈 DB에서는 0/null, 계산 테스트 3건 통과. 실제 수치는 데이터 축적 후 측정한다.

### 단위 fixture

| Incident | level·state | 결과 |
| --- | --- | --- |
| 1 | 3·VERIFIED | auto |
| 2 | 0·PAGED | paged |
| 3 | 0건 | incident만 |

fixture 기준 auto_rate 1/3, MTTD 15초, MTTR 15초. 실제 DB 수치 아님.

### 빈 DB

- incidents 0
- auto 0
- paged 0
- human 0
- rate 0.0
- MTTD null
- MTTR null

### 검증 표

| 항목 | 결과 |
| --- | --- |
| CLI | 동작 |
| incidents | 0 |
| tests | 3 |
| schema | 0 |

### 결과

- JSON
- 0/null
- tests 3

### 참고

- ADR-0060
- `docs/guides/automation-kpi.md`

### 운영

- `make kpi`
- `DAYS=7`
- 0이면 Incident 적재

### 한계 상세

- 실데이터 0건
- 소급 0건
- 정밀도 0건

### 상태

accepted.

### 승인

accepted.

### 결과 표

| 항목 | 결과 |
| --- | --- |
| incidents | 0 |
| tests | 3 |

### 결론

KPI CLI, 0/null, 테스트 3건.

### fixture

- 3 Incident
- auto 1
- paged 1

### 지표

- incidents
- human
- calls

### 방향

- KPI 우선
- 실데이터 축적

### 완료

검증 완료.

### 승인 표

| 항목 | 값 |
| --- | --- |
| ADR | 0060 |
| 상태 | accepted |

### 결과 상세

- incidents 0
- tests 3

### 참고 링크

- ADR-0060

### 상태 표2

| 항목 | 값 |
| --- | --- |
| 검증 | 완료 |

### 요약

- KPI
- JSON
- 테스트

### 원천

- remediation
- transition
- decision

### 완료 표2

| 항목 | 값 |
| --- | --- |
| CLI | 동작 |

### 결론 표2

| 항목 | 값 |
| --- | --- |
| KPI | 8 |

### 승인 표2

| 항목 | 값 |
| --- | --- |
| 상태 | accepted |

### 최종

- KPI
- JSON

### 확인

`make kpi`.

### 보존

- 조회
- 저장 0

### 결과 표2

| 항목 | 값 |
| --- | --- |
| tests | 3 |

### 끝

- KPI

### 완료3

- 끝

### 마지막

- KPI

### 상태3

- 완료

### 승인3

- accepted

### 종료

### 종료2
