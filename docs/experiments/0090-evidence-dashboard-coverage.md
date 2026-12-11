# EXP-0090: 인프라 dashboard별 증거 캡처 범위

- 날짜: 2026-12-09
- 작업: ADR-0063 개정
- 대상: evidence-capture 8092, Playwright Chromium

## 질문

- target-system 외 PostgreSQL·Loki·spanmetrics·Tempo dashboard의 단일 panel 캡처가 동작하는가
- panel title·설명·관찰값·Grafana/Tempo 링크의 대화 전달 가능성

## 조건

| 항목 | 값 |
| --- | --- |
| trace ID | `cd782b1e7ebbd15a03fe3adfd306bb42` |
| 시간 범위 | `2026-12-08T22:17:00+09:00` ~ `22:33:00+09:00` |
| interval | `1m` |
| viewport | 1100×700 |

## 결과

| dashboard | panel | 결과 | elapsed | 원시 경로(로컬 보관, ADR-0082) |
| --- | --- | --- | --- | --- |
| aiops-target-system | 4 p95 지연 | 201 | 18.613초 | `docs/evidence/20261208T131700-cd782b1e-1796735820000-aiops-target-system-4/` |
| aiops-postgres | 1 Connections | 201 | 15.453초 | `docs/evidence/20261208T131700-cd782b1e-1796735820000-aiops-postgres-1/` |
| aiops-logs | 1 Service logs | 201 | 15.908초 | `docs/evidence/20261208T131700-cd782b1e-1796735820000-aiops-logs-1/` |
| aiops-spanmetrics | 2 Span p95 | 201 | 14.655초 | `docs/evidence/20261208T131700-cd782b1e-1796735820000-aiops-spanmetrics-2/` |
| aiops-traces | 1 Trace search | 201 | 13.683초 | `docs/evidence/20261208T131700-cd782b1e-1796735820000-aiops-traces-1/` |

- 모든 캡처 PNG 1100×700
- p95 panel observation에 `443 ms` 포함
- logs panel observation에 Loki 로그 라인 포함
- spanmetrics·traces panel은 canvas 축 값이 observation에 미포함

## 해석

- dashboard별 `panel_id` catalog와 단일 panel 캡처가 동작
- Loki는 로그 텍스트가 observation에 포함되어 설명 근거로 사용 가능
- spanmetrics·traces는 이미지와 Grafana/Tempo 링크를 주 근거로 사용

## 한계

- canvas 축의 수치 전체를 observation으로 추출 미지원
- logs panel은 Loki 자체 WAL 로그가 혼입 가능
- panel catalog는 대시보드 변경 시 수동 갱신 필요

## 원시 데이터

- `docs/evidence/20261208T131700-cd782b1e-1796735820000-aiops-*/evidence.json` — 로컬 보관(ADR-0082)
- `docs/evidence/20261208T131700-cd782b1e-1796735820000-aiops-*/metrics.png` — 로컬 보관(ADR-0082)

## 재현 명령

```bash
curl -s -X POST http://127.0.0.1:8092/v1/captures \
  -H 'Content-Type: application/json' \
  -H 'Authorization: Bearer local-capture-token' \
  -d '{"trace_id":"cd782b1e7ebbd15a03fe3adfd306bb42","from":"2026-12-08T22:17:00+09:00","to":"2026-12-08T22:33:00+09:00","interval":"1m","dashboard_uid":"aiops-postgres","panel_id":1}'
```
