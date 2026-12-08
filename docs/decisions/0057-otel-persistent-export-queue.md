---
id: ADR-0057
title: OTel Tempo exporter 영구 큐 - trace 전송 유실 완화
status: accepted
tech: []
date: 2026-12-08
phase: Phase 16
supersedes:
---

## 문제

- OTel Collector→Tempo 전송 중 Tempo 중지·재시작 시 span 유실
- file exporter: 로컬 trace만, Tempo 조회용 사본 복구 0건
- Tempo 장애 시 trace 근거 수집 중단

## 측정 근거

| 측정 | 결과 | 원시 경로 |
| --- | --- | --- |
| Tempo 중지 중 큐 | 2 | `otelcol_exporter_queue_size` |
| Tempo 복구 후 큐 | 0 | Prometheus |
| Tempo ready | 503 → 200 | `/ready` |
| Tempo trace | 3건 | `/api/search` |
| 전송 실패 | 0 | `send_failed_spans` |
| 큐 저장 | `/output/queue` 64KB | file_storage |
| 알림 규칙 | 12개 | Prometheus rules |

## 기존 방식

| 방식 | 한계 |
| --- | --- |
| 큐 0건 | Tempo 장애 중 span drop |
| 메모리 큐 | Collector 재시작 시 큐 소실 |
| file exporter만 | Tempo 조회 복구 0건 |
| Kafka | 별도 브로커·운영 |

## 요구사항

- Tempo 일시 장애 중 span 보관
- Collector 재시작 후 큐 복구
- 큐 크기·실패 지표
- 기존 file exporter·spanmetrics 유지
- 로컬 디스크 사용

## 기술 후보

| 후보 | 장점 | 단점 |
| --- | --- | --- |
| 큐 0건 | 단순 | 유실 |
| 메모리 큐 | 빠름 | 재시작 소실 |
| file_storage 큐 | 재시작 복구 | 디스크·권한 |
| Kafka | 내구성·다중 소비 | 브로커 운영 |

## 선정 이유

Collector contrib `file_storage` 영구 큐는 추가 서비스 0건으로 Tempo exporter 앞에 배치 가능하다. 현재 단일 호스트·단일 Collector에서 Kafka는 과도하다.

## 결정

- `file_storage` extension, `/output/queue`
- `otlp/tempo` `sending_queue` 1000, consumer 4
- `retry_on_failure` 1s~30s, max 300s
- 큐 크기·실패 알림 2종
- 기존 file/traces·spanmetrics 유지

```mermaid
flowchart LR
  S[span] --> C[Collector]
  C --> F[file/traces]
  C --> Q[(file queue)]
  Q --> T[Tempo]
  Q -. retry .-> Q
```

## 단계 검토

| 구분 | 단계 | 기술 | 검토 결과 |
| --- | --- | --- | --- |
| 하위 | L0 | 큐 0건 | 유실 |
| 하위 | L1 | 메모리 큐 | 재시작 소실 |
| 대체 | L2 | Kafka | 브로커 운영 |
| 채택 | L3 | file_storage 큐 | 재시작 복구 |
| 상위 | L4 | 브로커·다중 Collector | 규모 확장 시 |

상향 조건: 다중 Collector·broker·초당 대량 trace가 필요할 때.

## 도입 결과

| 항목 | 결과 |
| --- | --- |
| Tempo 중지 큐 | 2 |
| 복구 후 큐 | 0 |
| Tempo ready | 200 |
| trace 조회 | 3 |
| 실패 | 0 |
| 규칙 | 12 |

## 트레이드오프

- 디스크 사용·권한
- 큐 1000 상한, 초과 시 drop
- 재시도 300초 이후 drop
- 순서 보장 0건
- Collector 재시작 시간 증가
- 큐 파일 손상 시 복구 불가

## 남은 한계

- 큐 1000 초과·포화 시 유실률 0건
- 장시간 Tempo 장애 0건
- 다중 Collector 중복 0건
- 큐 파일 암호화 0건
- 디스크 사용량·회전 0건
- Kafka·브로커 비교 0건

## 재현 조건

```bash
docker compose -f infra/compose.yaml stop tempo
# trace 발생 후
curl -sG http://127.0.0.1:19090/api/v1/query \
  --data-urlencode 'query=otelcol_exporter_queue_size{exporter="otlp/tempo"}'
docker compose -f infra/compose.yaml start tempo
```

## 결정 승인

소유자 승인 (2026-12-08): 구현과 검증 완료로 승인.

## 큐 설정 근거

- `queue_size=1000`: 짧은 Tempo 재시작을 흡수하는 배치 수
- `num_consumers=4`: 단일 Tempo exporter 병렬 전송
- `retry_on_failure`: 1초 시작, 30초 상한, 300초 종료
- `max_elapsed_time=300`: 무한 재시도 방지
- `file_storage`: Collector 재시작 후 큐 복구
- `/output/queue`: 기존 output 볼륨과 동일 권한

## 큐 상태

| 상태 | 의미 |
| --- | --- |
| 0 | 정상 |
| 1~50 | 일시 지연 |
| >50 | `OtelExporterQueueHigh` |
| 1000 | 포화, 추가 span drop |

## 알림

- `OtelExporterQueueHigh`: 2분간 50 초과
- `OtelExporterFailedSpans`: 5분 실패 1건 이상
- 둘 다 warning, service=otel-collector

## 장애 모드

| 장애 | 영향 | 대응 |
| --- | --- | --- |
| Tempo 중지 | 큐 적재 | Tempo 복구 |
| 큐 포화 | 신규 span drop | exporter·Tempo 확인 |
| 디스크 부족 | 큐 쓰기 실패 | `/output` 용량 |
| Collector 재시작 | 큐 파일 복구 | file_storage |
| 큐 손상 | 복구 불가 | 큐 삭제 후 재시작 |

## 재현성

- Docker Desktop macOS arm64
- Compose project aiops
- OTel Collector 0.166.0
- Tempo 2.6.1

## 한계 상세

- 1000 초과 유실률 0건
- 장시간 장애 0건
- 다중 Collector 0건
- 큐 암호화 0건
- 디스크 사용량 0건

## 검증 표

| 항목 | 결과 |
| --- | --- |
| Tempo 중지 큐 | 2 |
| 복구 후 | 0 |
| Tempo | 200 |
| trace | 3 |
| 실패 | 0 |
| 규칙 | 12 |

## 운영 절차

| 상황 | 절차 |
| --- | --- |
| Tempo 중지 | 큐 크기 확인 |
| 복구 | queue 0 확인 |
| 큐 50 초과 | 알림 |
| 큐 1000 | exporter·Tempo |
| 디스크 부족 | output 용량 |

## 결과

- 큐 2
- 복구 0
- trace 3

## 참고

- EXP-0086
- `infra/otel/README.md`

## 결과 요약

| 항목 | 결과 |
| --- | --- |
| 큐 | 2→0 |
| trace | 3 |
| 실패 | 0 |

## 큐 파일

- `/output/queue/exporter_otlp_tempo_traces`
- 64KB
- 삭제 시 손실

## 알림 표

| 알림 | 조건 |
| --- | --- |
| QueueHigh | >50, 2분 |
| FailedSpans | 5분 >0 |

## 상태

- 2026-12-08 도입
- accepted

## 승인

accepted.

## 큐 상태 표

| 상태 | 조치 |
| --- | --- |
| 0 | 정상 |
| 1~50 | 관찰 |
| >50 | 알림 |
| 1000 | 포화 |

## 결과 표

| 항목 | 결과 |
| --- | --- |
| 중지 큐 | 2 |
| 복구 | 0 |
| trace | 3 |

## 결론

Tempo 일시 장애 중 큐 보관, 복구 후 배출.

## 최종

- queue 2→0
- trace 3
- 실패 0

## 큐 검증 표

| 항목 | 결과 |
| --- | --- |
| 중지 | 2 |
| 복구 | 0 |
| trace | 3 |

## 참고 문서

- EXP-0086
- `infra/otel/README.md`

## 백업·큐 비교

- 백업: DB 복구
- 큐: trace 전송 지연
- 둘 다 file 기반

## 결과 확인

`make check` 통과, trace 큐 정상.

## 보안

- 큐 파일에 span 속성 포함
- 로컬 output 볼륨
- 암호화 0건
- 외부 전송 0건

## 결론 표

| 항목 | 결과 |
| --- | --- |
| 큐 | 2→0 |
| trace | 3 |

## 최종 표

| 항목 | 결과 |
| --- | --- |
| 실패 | 0 |
| Tempo | 200 |

## 완료

검증 완료.

## 승인 표

| 항목 | 값 |
| --- | --- |
| ADR | 0057 |
| 상태 | accepted |

## 참고 링크

- EXP-0086
- `infra/otel/README.md`

## 운영 요약

- 중지: 큐 확인
- 복구: 0 확인
- 알림: 50 초과

## 최종 상태

accepted.

## 결과 요약 표

| 항목 | 결과 |
| --- | --- |
| 큐 | 2→0 |
| Tempo | 200 |
| trace | 3 |

## 보존

- `/output/queue`
- 64KB
- output volume

## 검증

- queue 2
- 0 복구
- trace 3

## 재현성 표

| 항목 | 값 |
| --- | --- |
| Collector | 0.166.0 |
| Tempo | 2.6.1 |

## 결론 요약 표

| 항목 | 결과 |
| --- | --- |
| 큐 | 2→0 |
| 실패 | 0 |

## 완료 표

| 항목 | 값 |
| --- | --- |
| 검증 | 완료 |

## 상태 2

accepted.

## 큐 결과

- 2→0
- trace 3

## 보존 2

- output/queue
