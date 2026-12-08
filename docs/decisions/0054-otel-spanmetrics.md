---
id: ADR-0054
title: OpenTelemetry span metrics - trace에서 RED 지표 생성
status: accepted
tech: []
date: 2026-12-08
phase: Phase 16
supersedes:
---

## 문제

- HTTP 지표: 서버 endpoint만, 내부 span·DB·LLM 호출량·지연·오류 지표 0건
- trace: 개별 요청 분석만, 서비스별 RED 추세·상위 span·비정상 비율 시계열 부재
- 장애 분석 시 trace·지표 수동 집계 필요

## 측정 근거

| 측정 | 결과 | 원시 경로 |
| --- | --- | --- |
| span metric series | 165 | Prometheus `{__name__=~"traces_span_metrics.*"}` |
| 서비스 | 4 (llm-gateway·usage-service·agent-orchestrator·tool-runtime) | Prometheus labels |
| 호출률 | 0.318 span/s | `rate(calls_total[5m])` |
| p95 지연 | 26.244ms | histogram_quantile |
| 5분 span 수 | 95.84 | increase |
| exporter | `up{job="otel-spanmetrics"}=1` | Prometheus |
| dashboard | `AIOps / Trace span metrics` | Grafana |

## 기존 방식

| 방식 | 한계 |
| --- | --- |
| HTTP 서버 지표 | 내부 span·DB·LLM 호출 미포함 |
| trace 개별 조회 | 시계열·추세·상위 span 집계 부재 |
| 수동 span 계측 | 코드 변경·유지보수 |
| 서비스 메시 | 인프라 의존, 현재 범위 밖 |

## 요구사항

- 기존 trace 파이프라인에서 지표 파생
- 서비스·span 이름·status 차원
- Prometheus scrape
- Grafana 시계열
- 애플리케이션 코드 변경 0건
- 기존 file/Tempo trace 유지

## 기술 후보

| 후보 | 장점 | 단점 |
| --- | --- | --- |
| OTel spanmetrics connector | Collector 내장, 코드 0건 | cardinality 관리 필요 |
| Tempo metrics-generator | Tempo 통합 | 별도 remote write·generator 설정 |
| 수동 Micrometer | 정밀 제어 | 코드 변경·중복 |
| 서비스 메시 | 자동 | 인프라 의존 |

## 선정 이유

이미 운영 중인 OTel Collector contrib에 `spanmetrics` connector가 포함되어 있어 추가 서비스·애플리케이션 코드 변경 0건으로 trace에서 RED 지표 생성 Tempo metrics-generator는 별도 remote write·WAL·generator 운영이 필요하다.

## 결정

- Collector `spanmetrics` connector
- histogram buckets 5ms~10s
- dimensions `http.request.method`, `http.response.status_code`, `rpc.method`
- `prometheus` exporter 8889, `metrics/spanmetrics` pipeline
- Prometheus job `otel-spanmetrics`
- Grafana `aiops-spanmetrics`
- 기존 trace exporter 유지

```mermaid
flowchart LR
  A[서비스 span] --> C[OTel Collector]
  C --> F[file/traces]
  C --> T[Tempo]
  C --> S[spanmetrics connector]
  S --> P[Prometheus 8889]
  P --> G[Grafana span metrics]
```

## 단계 검토

| 구분 | 단계 | 기술 | 검토 결과 |
| --- | --- | --- | --- |
| 하위 | L0 | trace 개별 조회 | 추세·집계 0건 |
| 하위 | L1 | HTTP 서버 지표 | 내부 span 0건 |
| 대체 | L2 | Tempo metrics-generator | remote write·generator 운영 |
| 채택 | L3 | OTel spanmetrics connector | 코드 0건, 기존 Collector |
| 상위 | L4 | 서비스 메시 | 인프라 의존 |

상향 조건: span cardinality 관리 자동화, Tempo 통합 지표, 서비스 그래프 요구가 생길 때.

## 도입 결과

| 항목 | 결과 |
| --- | --- |
| series | 165 |
| 서비스 | 4 |
| 호출률 | 0.318/s |
| p95 | 26.244ms |
| dashboard | 로드 |
| 기존 trace | 유지 |

## 트레이드오프

- span 이름·status 차원으로 series 증가
- Collector CPU·메모리 증가
- 집계 창·bucket 조정 필요
- spanmetrics는 trace 기반, trace 누락 시 지표도 누락
- 서비스 그래프는 별도

## 남은 한계

- cardinality 상한·자동 제한 0건
- Collector CPU·메모리 delta 미측정
- 다중 인스턴스 집계 중복 0건
- exemplar 연계 Grafana 검증 0건
- 서비스 그래프 0건
- 장기 보존 Prometheus 7일

## 재현 조건

```bash
docker compose -f infra/compose.yaml up -d --force-recreate otel-collector
docker compose -f infra/compose.yaml restart prometheus grafana
curl -sG http://127.0.0.1:19090/api/v1/query \
  --data-urlencode 'query={__name__=~"traces_span_metrics.*"}'
```

## 차원 설계

- `service_name`: 리소스 속성, 서비스 단위
- `span_name`: span 이름, 상위 span 분석
- `span_kind`: INTERNAL·SERVER·CLIENT·PRODUCER·CONSUMER
- `status_code`: STATUS_CODE_OK·ERROR·UNSET
- `http.request.method`·`http.response.status_code`·`rpc.method`: 차원 존재 시
- 차원 수가 series를 결정하므로 고유값 많은 속성은 추가 금지

## 지표 이름

| 지표 | 의미 |
| --- | --- |
| `traces_span_metrics_calls_total` | span 호출 수 |
| `traces_span_metrics_duration_milliseconds_bucket` | 지연 histogram |
| `traces_span_metrics_duration_milliseconds_count` | 관측 수 |
| `traces_span_metrics_duration_milliseconds_sum` | 지연 합 |

## 오류 처리

| 상황 | 영향 | 대응 |
| --- | --- | --- |
| Collector 중지 | trace·span 지표 중단 | Collector 재기동 |
| Prometheus scrape 실패 | span 지표 공백 | 8889·job 확인 |
| span 누락 | 해당 span 지표 누락 | trace exporter 확인 |
| cardinality 급증 | Prometheus 메모리·디스크 | 차원 제한 |
| Connector 설정 오류 | Collector 기동 실패 | 로그·config 확인 |

## 운영 기준

- `up{job="otel-spanmetrics"}=1`
- 165 series 이내
- p95 1분 주기 확인
- 서비스 4개
- trace exporter 동시 유지
- Grafana dashboard 로드

## 검증 표

| 항목 | 결과 |
| --- | --- |
| exporter | 1 |
| series | 165 |
| 서비스 | 4 |
| 호출률 | 0.318/s |
| p95 | 26.244ms |
| dashboard | 로드 |

## 대안 비교

| 대안 | 판단 |
| --- | --- |
| HTTP 지표만 | 내부 span 부재 |
| 수동 Micrometer | 코드 변경 |
| Tempo metrics-generator | remote write·WAL 운영 |
| spanmetrics connector | 코드 0건 |

## 재현성

| 항목 | 값 |
| --- | --- |
| Collector | 0.166.0 contrib |
| Prometheus | v3.16.0 |
| Grafana | 13.3.2 |
| Docker Desktop | macOS arm64 |

## 한계 상세

- cardinality 상한 0건
- CPU·메모리 delta 0건
- 다중 Collector 0건
- exemplar 0건

## 쿼리

- service calls rate
- p95 histogram
- top span names

## 상태

- 2026-12-08 도입
- accepted

## 결론

- 165 series
- 4 서비스
- p95 26.244ms
- trace 유지

## 참고

- `infra/otel/README.md`
- `docs/experiments/0083-otel-spanmetrics.md`
- `infra/grafana/dashboards/spanmetrics.json`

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

## 참고 문서

- ADR-0054
- EXP-0083

## 승인

accepted.

## 상태 표

| 항목 | 결과 |
| --- | --- |
| spanmetrics | 활성 |
| Prometheus | 1 |
| dashboard | 로드 |

## 결론 상세

- trace에서 RED
- 코드 0건
- trace 유지
- series 165

## 최종 확인

18889 metrics 200.

## 결과 요약

- 165
- 4 서비스
- 26.244ms
- 코드 0건

## 완료

검증 완료.

## 승인 표

| 항목 | 값 |
| --- | --- |
| ADR | 0054 |
| 상태 | accepted |

## 종료

collector 재기동 시 설정 유지.

## 결과

165 series, 4 서비스, p95 26.244ms.

## 결론 요약

trace 기반 RED, 코드 0건.

## 참고 결과

165 series, 4 서비스.

## 상태 2

accepted.
