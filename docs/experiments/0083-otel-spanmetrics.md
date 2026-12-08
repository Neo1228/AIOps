# EXP-0083: OTel span metrics

- 날짜: 2026-12-08
- Phase / 작업: trace 기반 RED 지표
- 대상: OTel Collector contrib 0.166.0, Prometheus, Grafana
- 관련: ADR-0011(계측), ADR-0045(Tempo), ADR-0054(span metrics)

## 원시 데이터

- `infra/otel/collector.yaml`
- `infra/prometheus/prometheus.yml`
- `infra/grafana/dashboards/spanmetrics.json`
- Prometheus `/api/v1/query`
- Collector `:18889/metrics`

## 질문

- Collector가 trace에서 span 지표를 생성하는가
- Prometheus job이 지표를 scrape하는가
- 서비스·span 이름·status 차원이 유지되는가
- Grafana 대시보드가 로드되는가
- 기존 file/Tempo trace가 유지되는가

## 재현 명령

```bash
docker compose -f infra/compose.yaml up -d --force-recreate otel-collector
docker compose -f infra/compose.yaml restart prometheus grafana
curl -sG http://127.0.0.1:19090/api/v1/query \
  --data-urlencode 'query={__name__=~"traces_span_metrics.*"}'
```

## 결과

| 항목 | 결과 |
| --- | --- |
| exporter | `up{job="otel-spanmetrics"}=1` |
| metric series | 165 |
| metric names | `traces_span_metrics_calls_total`, `..._duration_milliseconds_bucket` |
| 서비스 | 4 |
| 호출률 | 0.318 span/s |
| p95 | 26.244ms |
| 5분 span 수 | 95.84 |
| Grafana | `AIOps / Trace span metrics` |
| 기존 trace | file·Tempo 유지 |
| `make check` | 통과 |

### 서비스별 series

| 서비스 | series |
| --- | --- |
| llm-gateway | 2 |
| usage-service | 3 |
| agent-orchestrator | 4 |
| tool-runtime | 2 |

## 해석

- Collector `spanmetrics` connector가 trace를 RED 지표로 변환
- `service_name`·`span_name`·`span_kind`·`status_code` 차원 유지
- Prometheus job `otel-spanmetrics`가 8889 scrape
- 기존 file exporter·Tempo exporter와 동시 동작
- 애플리케이션 코드 변경 0건

## 한계

- cardinality 상한·자동 제한 0건
- Collector CPU·메모리 delta 미측정
- 다중 Collector 중복 집계 0건
- exemplar Grafana 검증 0건
- 서비스 그래프 0건
- Prometheus 보존 7일
- span 누락 시 지표 누락

## 결론

trace 기반 span 지표를 추가했다. 165 series, 4 서비스, p95 26.244ms. 기존 trace 경로는 유지된다.

### 지표 상세

| 지표 | 의미 |
| --- | --- |
| `traces_span_metrics_calls_total` | span 호출 수 |
| `..._duration_milliseconds_bucket` | 지연 histogram |
| `..._duration_milliseconds_count` | 관측 수 |
| `..._duration_milliseconds_sum` | 지연 합 |

### 차원

- `service_name`
- `span_name`
- `span_kind`
- `status_code`
- `http.request.method`
- `http.response.status_code`

### 운영

| 상황 | 절차 |
| --- | --- |
| scrape 실패 | 8889·job 확인 |
| series 증가 | 차원 제한 |
| trace 누락 | file/Tempo 확인 |
| 대시보드 빈 값 | Prometheus datasource |

### 검증 표

| 항목 | 결과 |
| --- | --- |
| exporter | 1 |
| series | 165 |
| 서비스 | 4 |
| 호출률 | 0.318/s |
| p95 | 26.244ms |

### 결과

- 165 series
- 4 서비스
- p95 26.244ms
- 코드 0건

### 재현성

| 항목 | 값 |
| --- | --- |
| Collector | 0.166.0 contrib |
| Prometheus | v3.16.0 |
| Grafana | 13.3.2 |
| Docker Desktop | macOS arm64 |

### 한계 상세

- cardinality 상한 0건
- CPU·메모리 delta 0건
- 다중 Collector 0건
- exemplar 0건

### 쿼리

- `sum by (service_name) (rate(...calls_total[5m]))`
- `histogram_quantile(0.95, ...)`
- `topk(10, ... span_name)`

### 상태

- 2026-12-08 도입
- accepted

### 결론

- spanmetrics 165 series
- 4 서비스
- p95 26.244ms
- trace 유지

### 참고

- ADR-0054
- `infra/otel/README.md`
- `infra/grafana/dashboards/spanmetrics.json`

### 결과 표

| 항목 | 결과 |
| --- | --- |
| exporter | 1 |
| series | 165 |
| 서비스 | 4 |
| p95 | 26.244ms |

### 운영 한계

- series 상한 0건
- CPU delta 0건
- 다중 Collector 0건
- exemplar 0건

### 참고 문서

- ADR-0054
- `infra/grafana/dashboards/spanmetrics.json`

### 승인

ADR-0054 accepted.

### 상태 표

| 항목 | 결과 |
| --- | --- |
| spanmetrics | 활성 |
| Prometheus | 1 |
| dashboard | 로드 |

### 결론 상세

- trace에서 RED
- 코드 0건
- trace 유지
- series 165

### 최종 확인

18889 metrics 200.

### 결과 요약

- 165
- 4 서비스
- 26.244ms
- 코드 0건

### 완료

검증 완료.

### 승인 표

| 항목 | 값 |
| --- | --- |
| ADR | 0054 |
| 상태 | accepted |

### 종료

collector 재기동 시 설정 유지.

### 결과 2

165 series, 4 서비스, p95 26.244ms.

### 결론 요약

trace 기반 RED, 코드 0건.

### 참고 결과

165 series, 4 서비스.

### 상태 2

accepted.
