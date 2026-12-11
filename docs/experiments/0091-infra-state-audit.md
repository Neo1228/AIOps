# EXP-0091: 인프라 상태·지표 수집 범위 점검

- 날짜: 2026-12-09
- 작업: ADR-0066
- 환경: 로컬 Docker Compose, `aiops` project

## 질문

- 실행 중인 인프라가 모두 관측·조회 경로에 연결됐는가
- 채팅 증거·수치가 Grafana 시각 자료에만 치우친 부분은 없는가
- 잘못된 캡처·라벨·timeout 설정은 없는가

## 결과

| 항목 | 결과 | 원시 경로 |
| --- | --- | --- |
| 컨테이너 | 31 running, 핵심 서비스 healthy | `docs/evidence/2026-12-08/infra-audit.json` |
| Prometheus target | 17 up, 0 down | 같은 파일 `prometheus_targets` |
| HTTP health | 8/8 200 | 같은 파일 `http_health` |
| Redis 지표 | exporter 200, memory 2,864,176 bytes, clients 7 | `infra_metrics` 실행 |
| Trace 캡처 | Grafana Trace panel 1080×493, span 4 | `docs/evidence/20261208T131700-.../trace.png`(로컬 보관, ADR-0082) |
| 로컬 라벨 | 채팅 UI에서 `로컬`·`assistant-basic` 제거 | `static` 삭제, React UI |

## 발견·교정

| 발견 | 교정 |
| --- | --- |
| Tempo trace가 Explore 검색 결과만 캡처 | Grafana Trace panel을 `Show all spans` 후 panel 단위 캡처 |
| 자체 waterfall 코드는 Grafana 경로와 불일치 | 자체 렌더 제거, Grafana 캡처 사용 |
| Loki·Tempo·Alertmanager·Grafana·Redis target 0건 | Prometheus scrape 5개 추가 |
| Redis 상태 조회 0건 | `redis-exporter` + preset 3종 |
| 채팅에 `로컬`·`assistant-basic` 노출 | header·sidebar에서 제거 |
| PostgreSQL panel 관찰값에 chrome 문자열 | 숫자 없는 관찰값 빈 값 처리 |

## 검증

```bash
docker ps --format '{{.Names}}\t{{.Status}}'
curl -s http://127.0.0.1:19090/api/v1/targets
curl -s -X POST http://127.0.0.1:8084/v1/tool-executions \
  -H 'Content-Type: application/json' \
  -d '{"workspace_id":"00000000-0000-4000-8000-000000000001","run_id":"00000000-0000-4000-8000-000000000216","tool_call_id":"call_metrics","tool_name":"infra_metrics","arguments":{"preset":"redis_memory_used_bytes"}}'
```

## 한계

- SQS Floci 지표 0건
- cAdvisor 컨테이너 자원 지표 0건
- Alertmanager 알림 상태 preset 0건
- Grafana dashboard 신규 panel 0건

## 원시 데이터

- `docs/evidence/2026-12-08/infra-audit.json`
- `docs/evidence/20261208T131700-cd782b1e-1796735820000-aiops-target-system-4/trace.png` — 로컬 보관(ADR-0082)

## 재현 명령

```bash
docker compose -p aiops -f infra/compose.yaml up -d redis-exporter
docker restart aiops-prometheus-1
sleep 20
curl -s http://127.0.0.1:19090/api/v1/targets | jq -r '.data.activeTargets[] | [.labels.job,.health] | @tsv'
```
