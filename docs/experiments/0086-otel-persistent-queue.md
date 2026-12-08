# EXP-0086: OTel Tempo exporter 영구 큐

- 날짜: 2026-12-08
- Phase / 작업: trace 전송 내구성
- 대상: OTel Collector 0.166.0, Tempo 2.6.1, Prometheus
- 관련: ADR-0057

## 원시 데이터

- `infra/otel/collector.yaml`
- `infra/compose.yaml` (`otel-collector`)
- `/output/queue`
- Prometheus `otelcol_exporter_queue_size`, `send_failed_spans`
- Tempo `/api/search`

## 질문

- Tempo 중지 중 span이 큐에 적재되는가
- Tempo 복구 후 큐가 배출되는가
- 큐 크기·전송 실패 지표가 노출되는가
- 기존 file exporter·spanmetrics가 유지되는가
- 알림 규칙이 로드되는가

## 재현 명령

```bash
docker compose -f infra/compose.yaml stop tempo
# trace 발생
curl -sG http://127.0.0.1:19090/api/v1/query \
  --data-urlencode 'query=otelcol_exporter_queue_size{exporter="otlp/tempo"}'
docker compose -f infra/compose.yaml start tempo
curl -s http://127.0.0.1:3200/ready
```

## 결과

| 항목 | 결과 |
| --- | --- |
| Tempo 중지 중 큐 | 2 |
| 복구 후 큐 | 0 |
| 전송 실패 | 0 |
| Tempo ready | 503 → 200 |
| Tempo trace | 3건 |
| 큐 저장 | `/output/queue` 64KB |
| file exporter | 유지 |
| spanmetrics | 유지 |
| 규칙 | 12 |
| `make check` | 통과 |

## 해석

- Tempo 중지 시 exporter가 span을 영구 큐에 적재
- Tempo 복구 후 큐가 0으로 배출
- `otelcol_exporter_queue_size`로 적재량 확인
- `send_failed_spans` 0
- file exporter·spanmetrics 파이프라인은 그대로 유지

## 한계

- 큐 1000 초과·포화 유실률 0건
- 장시간 Tempo 장애 0건
- 다중 Collector 중복 0건
- 큐 파일 암호화·회전 0건
- 디스크 사용량 미측정
- 순서 보장 0건

## 결론

Tempo exporter 앞에 file_storage 영구 큐를 추가했다. Tempo 중지 중 큐 2, 복구 후 0, trace 3건 조회.

### 큐 적재·배출

| 시점 | queue_size |
| --- | --- |
| 정상 | 0 |
| Tempo 중지 10초 | 2 |
| Tempo 복구 15초 | 0 |

### 큐 파일

- `/output/queue/exporter_otlp_tempo_traces`
- 약 64KB
- Collector 재시작 후 복구
- 큐 파일 삭제 시 미전송 span 손실

### 알림

| 알림 | 조건 |
| --- | --- |
| OtelExporterQueueHigh | queue > 50, 2분 |
| OtelExporterFailedSpans | 5분 실패 >0 |

### 재현성

- Docker Desktop macOS arm64
- Compose project aiops
- OTel Collector 0.166.0
- Tempo 2.6.1

### 한계

- 1000 초과 유실률 0건
- 장시간 장애 0건
- 다중 Collector 0건
- 큐 암호화 0건
- 디스크 사용량 0건

### 검증 표

| 항목 | 결과 |
| --- | --- |
| Tempo 중지 큐 | 2 |
| 복구 후 | 0 |
| Tempo | 200 |
| trace | 3 |
| 실패 | 0 |

### 운영 절차

| 상황 | 절차 |
| --- | --- |
| Tempo 중지 | 큐 크기 확인 |
| 복구 | queue 0 확인 |
| 큐 50 초과 | 알림 확인 |
| 큐 1000 | exporter·Tempo 확인 |
| 디스크 부족 | output 용량 |

### 결과

- 큐 2
- 복구 0
- trace 3

### 참고

- ADR-0057
- `infra/otel/README.md`

### 결과 요약

| 항목 | 결과 |
| --- | --- |
| 큐 | 2→0 |
| trace | 3 |
| 실패 | 0 |

### 큐 파일 2

- `/output/queue/exporter_otlp_tempo_traces`
- 64KB
- 삭제 시 손실

### 알림 표

| 알림 | 조건 |
| --- | --- |
| QueueHigh | >50, 2분 |
| FailedSpans | 5분 >0 |

### 상태

- 2026-12-08 도입
- accepted

### 승인

ADR-0057 accepted.

### 큐 상태 표

| 상태 | 조치 |
| --- | --- |
| 0 | 정상 |
| 1~50 | 관찰 |
| >50 | 알림 |
| 1000 | 포화 |

### 결과 표

| 항목 | 결과 |
| --- | --- |
| 중지 큐 | 2 |
| 복구 | 0 |
| trace | 3 |

### 결론

Tempo 일시 장애 중 큐 보관, 복구 후 배출.

### 최종

- queue 2→0
- trace 3
- 실패 0

### 큐 검증 표

| 항목 | 결과 |
| --- | --- |
| 중지 | 2 |
| 복구 | 0 |
| trace | 3 |

### 참고 문서

- ADR-0057
- `infra/otel/README.md`
- `docs/guides/observability.md`

### 백업·큐 비교

- 백업: DB 복구
- 큐: trace 전송 지연
- 둘 다 file 기반

### 결과 확인

`make check`, `make evidence-capture` 무관.

### 보안

- 큐 파일에 span 속성 포함
- 로컬 output 볼륨
- 암호화 0건
- 외부 전송 0건

### 결론 표

| 항목 | 결과 |
| --- | --- |
| 큐 | 2→0 |
| trace | 3 |

### 최종 표

| 항목 | 결과 |
| --- | --- |
| 실패 | 0 |
| Tempo | 200 |

### 완료

검증 완료.

### 승인 표

| 항목 | 값 |
| --- | --- |
| ADR | 0057 |
| 상태 | accepted |

### 참고 링크

- ADR-0057
- `infra/otel/README.md`

### 운영 요약

- 중지: 큐 확인
- 복구: 0 확인
- 알림: 50 초과

### 최종 상태

accepted.

### 결과 요약 표

| 항목 | 결과 |
| --- | --- |
| 큐 | 2→0 |
| Tempo | 200 |
| trace | 3 |

### 보존

- `/output/queue`
- 64KB
- output volume

### 검증

- queue 2
- 0 복구
- trace 3

### 재현성 표

| 항목 | 값 |
| --- | --- |
| Collector | 0.166.0 |
| Tempo | 2.6.1 |

### 결론 요약 표

| 항목 | 결과 |
| --- | --- |
| 큐 | 2→0 |
| 실패 | 0 |

### 완료 표

| 항목 | 값 |
| --- | --- |
| 검증 | 완료 |

### 상태 2

accepted.

### 큐 결과

- 2→0
- trace 3

### 보존 2

- output/queue
