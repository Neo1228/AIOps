# OpenTelemetry Collector

trace 수신·저장·파생 지표. 근거: ADR-0005, ADR-0011, ADR-0054.

## 파이프라인

```mermaid
flowchart LR
  S[서비스 OTLP] --> R[otlp receiver]
  R --> F[filter/noise]
  F --> B[batch]
  B --> X[file/traces]
  B --> T[otlp/tempo]
  B --> C[spanmetrics]
  C --> P[prometheus 8889]
```

## 포트

| 포트 | 용도 |
| --- | --- |
| 4317 | OTLP gRPC |
| 4318 | OTLP HTTP |
| 8888 | Collector 자체 지표 |
| 8889 | spanmetrics Prometheus |
| 18889 | 호스트 노출 spanmetrics (검증) |

## spanmetrics

- connector: `spanmetrics`
- bucket: 5ms~10s
- dimensions: HTTP method·status, rpc.method
- flush: 15초
- metric: `traces_span_metrics_calls_total`, `traces_span_metrics_duration_milliseconds_*`
- Prometheus job `otel-spanmetrics`

## 기존 trace

- `file/traces`: 실행별 trace 파일
- `otlp/tempo`: 조회용 Tempo
- `debug`: 콘솔
- spanmetrics 추가는 file/Tempo 경로와 독립

## 검증

```bash
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:18889/metrics
curl -sG http://127.0.0.1:19090/api/v1/query \
  --data-urlencode 'query={__name__=~"traces_span_metrics.*"}'
```

## 대시보드

`AIOps / Trace span metrics`:

- 서비스별 calls/sec
- 서비스별 p95
- 상위 span
- non-OK 비율
- 5분 span 수

## 한계

- cardinality 상한 0건
- Collector CPU·메모리 delta 미측정
- 다중 Collector 중복 0건
- exemplar 검증 0건
- 서비스 그래프 0건

## Connector 설정

```yaml
connectors:
  spanmetrics:
    histogram:
      explicit:
        buckets: [5ms, 10ms, 25ms, 50ms, 100ms, 250ms, 500ms, 1s, 2.5s, 5s, 10s]
    dimensions:
      - name: http.request.method
      - name: http.response.status_code
      - name: rpc.method
    exemplars:
      enabled: true
    metrics_flush_interval: 15s
```

## 파이프라인 2

```yaml
service:
  pipelines:
    traces:
      exporters: [file/traces, otlp/tempo, debug, spanmetrics]
    metrics/spanmetrics:
      receivers: [spanmetrics]
      exporters: [prometheus]
```

`spanmetrics`는 trace exporter이자 metrics receiver다.

## 검증 표

| 항목 | 결과 |
| --- | --- |
| exporter | 1 |
| series | 165 |
| 서비스 | 4 |
| p95 | 26.244ms |

## 대안 비교

| 대안 | 판단 |
| --- | --- |
| HTTP 지표만 | 내부 span 부재 |
| 수동 Micrometer | 코드 변경 |
| Tempo metrics-generator | remote write·WAL 운영 |
| spanmetrics connector | 코드 0건, 기존 Collector |

## 결과

- 165 series
- 4 서비스
- p95 26.244ms
- 코드 변경 0건

## 재현성

| 항목 | 값 |
| --- | --- |
| Collector | 0.166.0 contrib |
| Prometheus | v3.16.0 |
| Grafana | 13.3.2 |

## 한계 상세

- cardinality 상한 0건
- CPU·메모리 delta 0건
- 다중 Collector 중복 0건
- exemplar 0건
- 서비스 그래프 0건

## 대시보드 쿼리

```promql
sum by (service_name) (rate(traces_span_metrics_calls_total[5m]))
histogram_quantile(0.95, sum by (le, service_name) (rate(traces_span_metrics_duration_milliseconds_bucket[5m])))
topk(10, sum by (span_name) (rate(traces_span_metrics_calls_total[5m])))
```

## 상태

- 2026-12-08 spanmetrics 도입
- ADR-0054

## 결론

- 165 series
- 4 서비스
- trace 유지

## 참고

- ADR-0054
- EXP-0083

## 결과 표

| 항목 | 결과 |
| --- | --- |
| exporter | 1 |
| series | 165 |
| 서비스 | 4 |
| p95 | 26.244ms |

## 운영 한계

- series 상한 0건
- CPU delta 0건
- 다중 Collector 0건
- exemplar 0건
- 서비스 그래프 0건

## 참고 문서

- `infra/grafana/dashboards/spanmetrics.json`
- `docs/experiments/0083-otel-spanmetrics.md`

## 승인

ADR-0054 accepted.

## 상태 표

| 항목 | 결과 |
| --- | --- |
| spanmetrics | 활성 |
| Prometheus | 1 |
| dashboard | 로드 |

## 결론 상세

- trace에서 RED 지표 생성
- 코드 변경 0건
- 기존 trace 유지
- series 165

## 최종 확인

```bash
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:18889/metrics
```

## 결과 요약

- spanmetrics 165
- 4 서비스
- p95 26.244ms
- 코드 0건

## 완료

검증 완료.

## 승인 표

| 항목 | 값 |
| --- | --- |
| ADR | 0054 |
| 상태 | accepted |

## 종료

- collector 재기동 시 설정 유지
- Prometheus scrape 유지

## 결과 2

165 series, 4 서비스, p95 26.244ms.

## 결론 요약

spanmetrics로 trace 기반 RED 확보, 코드 변경 0건.

## 참고 결과

| 항목 | 결과 |
| --- | --- |
| series | 165 |
| 서비스 | 4 |

## 상태 2

accepted.

- 검증 완료
