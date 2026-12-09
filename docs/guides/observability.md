# 관측 가이드

target 서비스의 trace·지표·로그 확인 절차. 근거: ADR-0005(trace 저장), ADR-0011(계측 방식). 이름 규칙: `design-conventions.md` §7.

## 구성

| 대상 | 수단 | 위치 |
| --- | --- | --- |
| trace | OpenTelemetry Java agent(자동: Spring MVC, JDK HttpClient, JDBC, AWS SDK) + 수동 span(GenAI, SQS) → OTLP → Collector file exporter | `infra/otel/output/traces.jsonl` |
| 지표 | Micrometer `/actuator/prometheus` → Prometheus 15s scrape | <http://127.0.0.1:19090> |
| 화면 | Grafana 대시보드 "AIOps target 서비스 개요" | <http://127.0.0.1:13000> |
| 로그 | Spring Boot 구조화 로그(logstash JSON 한 줄), agent가 MDC에 `trace_id`·`span_id` 기록 | 컨테이너 stdout |
| 상태 이력 | `*_status_history.trace_id` = 전이 시점 trace ID | 서비스 DB |
| 오류 응답 | `ProblemDetail.trace_id` | HTTP 응답 본문 |

## span 이름

| 위치 | span | kind |
| --- | --- | --- |
| agent-orchestrator | `invoke_agent {agent_name}` → `chat {model}`, `execute_tool {tool_name}` | INTERNAL, CLIENT, INTERNAL |
| tool-runtime | `execute_tool {tool_name}` | INTERNAL |
| llm-gateway | `send model-usage-events` (메시지 속성 `traceparent` = 이 span). 서버 span에 `gen_ai.request.model`, `gen_ai.response.model`(`X-Upstream-Model`) | PRODUCER |
| llm-provider (Python) | `POST /v1/chat/completions`(FastAPI) → 업스트림 `POST`(httpx). `/health` 제외 | SERVER, CLIENT |
| usage-service | `process model-usage-events` (부모 = 메시지 속성 `traceparent`) | CONSUMER |
| 전 서비스 | HTTP `{method} {route}`, JDBC `{operation} {table}` (agent) | SERVER, CLIENT |

## trace 확인

```bash
python3 experiments/tools/trace_check.py infra/otel/output/traces.jsonl --list
python3 experiments/tools/trace_check.py infra/otel/output/traces.jsonl \
  --latest-root "POST /v1/conversations/{conversation_id}/messages" --follow-links --strict
python3 experiments/tools/trace_check.py infra/otel/output/traces.jsonl --trace-id <오류 응답 trace_id>
```

- 출력: 서비스 경유 순서, span 트리(시작 오프셋, 길이, GenAI·HTTP 주요 속성), 부모 누락 표시 `PARENT_MISSING`
- `--strict`: 부모 누락 1건 이상이면 종료 코드 1 (ADR-0005 요구사항 판정)
- Collector 제외 span: `/actuator/*`·`/admin/*` 요청, 빈 SQL(커넥션 검증)

## 지표 대응표

| 문서 이름 (OTel semconv) | Prometheus 이름 |
| --- | --- |
| `http.server.request.duration` | `http_server_request_duration_seconds_*` (태그 `http_route`, `http_response_status_code`, `error_type`) |
| `gen_ai.client.inference.duration` | `gen_ai_client_inference_duration_seconds_*` |
| `gen_ai.client.inference.operation.input_tokens`·`output_tokens` | `gen_ai_client_inference_operation_input_tokens_*`·`output_tokens_*` |
| `gen_ai.invoke_agent.duration`, `.inference_calls`, `.tool_calls` | `gen_ai_invoke_agent_duration_seconds_*`, `gen_ai_invoke_agent_inference_calls_*`, `gen_ai_invoke_agent_tool_calls_*` |
| `gen_ai.execute_tool.duration` | `gen_ai_execute_tool_duration_seconds_*` (agent-orchestrator·tool-runtime, `job`으로 구분) |
| `db.client.connection.count{state=used}` | `hikaricp_connections_active` |
| `db.client.connection.pending_requests` | `hikaricp_connections_pending` |
| `db.client.connection.timeouts` | `hikaricp_connections_timeout_total` |
| `mcp.tool.refresh.duration`·`failures`·`discovered` | `mcp_tool_refresh_duration_seconds_*`, `mcp_tool_refresh_failures_total`, `mcp_tool_discovered_*` |
| `messaging.client.sent.messages`, `messaging.client.consumed.messages`, `messaging.process.duration` | `messaging_client_sent_messages_total`, `messaging_client_consumed_messages_total`, `messaging_process_duration_seconds_*` |

- 지표 태그 `error.type`: 빈 값 = 성공
- 실험 전후 비교: 대시보드 변수 `baseline_offset`(점선 = offset 이전 같은 길이 구간)

## 호스트 실행

- `./gradlew :services:<svc>:bootRun`: agent 자동 부착(`build/otel/opentelemetry-javaagent.jar`), 기본 Collector `http://localhost:4318`. `OTEL_*` 환경 변수로 덮어쓰기
- Collector 미가동 시 서비스 동작 동일, agent 내보내기 실패 경고만 기록

### Tempo 조회

| 작업 | 명령 |
| --- | --- |
| trace_id | `make trace-query TRACE_ID=<32자 hex>` |
| 서비스 검색 | `make trace-search SERVICE=chat-api` |
| 기간 검색 | `make trace-search SERVICE=chat-api START=<unix> END=<unix>` |
| 원본 API | `curl -H 'Accept: application/json' http://127.0.0.1:3200/api/traces/<id>` |
| Grafana | <http://127.0.0.1:13000> → AIOps / Tempo traces |

- Tempo는 24시간 보존, 실행별 장기 보관은 `experiments/runs/<run_id>/traces.jsonl.gz`.
- 파일 exporter와 Tempo 동시 기록, 한쪽 실패의 다른 쪽 영향 0건
- 검색 CLI 지원 조건: `service.name`·기간·limit

### Tempo 설정

- 서비스: `grafana/tempo:2.6.1`, 127.0.0.1:3200, ADR-0045
- 저장: local block `/var/tempo/blocks`, WAL `/var/tempo/wal`, 24h retention
- Collector: `otlp/tempo` exporter, `file/traces`와 동시 기록
- Grafana: datasource `uid: tempo`, dashboard `tempo.json`
- 스모크: `make tempo-smoke`
- 파일 exporter 장애와 Tempo 장애는 서로 독립

### Loki 로그

| 항목 | 값 |
| --- | --- |
| 서비스 | `grafana/loki:3.4.2`, 127.0.0.1:3100 |
| 수집 | Alloy Docker socket, Compose 프로젝트 `aiops` |
| 보존 | 24h, filesystem |
| Grafana | datasource `uid: loki`, dashboard `logs.json` |
| CLI | `make log-query QUERY='{service="tool-runtime"}'` |

로그 라벨은 `service`·`container`·`stream`이며 JSON 원문에 `trace_id`가 포함된다. trace_id로 Tempo trace와 Loki 로그 대조 가능

Loki 조회 기본값은 60분·limit 100이다. trace_id·run_id는 라벨이 아니라 로그 본문 필터로 찾는다.
24시간 이전 로그는 `experiments/runs/<run_id>/`의 파일 로그를 사용한다.

### 알림

| 항목 | 값 |
| --- | --- |
| 규칙 | `infra/prometheus/rules/target-system.yml` 6개 |
| 라우팅 | Alertmanager 0.28.1 3-node, 127.0.0.1:19093·19094·19095 |
| 수신 | `alert-sink`, 127.0.0.1:18085 |
| 그룹 | `alertname`·`service`, 10초 대기 |
| 억제 | critical이 같은 service warning 억제 |
| 확인 | `make alert-smoke`, `/api/v1/rules` |

규칙은 서비스 다운, HTTP 5xx, HTTP p95, LLM p95, DB 대기, DB timeout을 포함한다.
알림 전달은 scrape·규칙 평가·`for`·그룹 대기 시간의 합이다.

### Alloy 로그 수집

| 항목 | 값 |
| --- | --- |
| 수집기 | `grafana/alloy:v1.8.3` |
| 설정 | `infra/alloy/config.alloy` |
| 포트 | 127.0.0.1:12345 UI·health·metrics |
| 라벨 | `service`·`container`·`stream`·`job` |
| Loki | `http://loki:3100/loki/api/v1/push` |
| 상태 | `alloy-data` |
| 스모크 | `make alloy-smoke` |
| 메트릭 | Prometheus job `alloy` |

Alloy는 Promtail을 대체한다. Docker target·Loki push·라벨은 동등하며, 메모리는 약 3.2배다.

### PostgreSQL

| 항목 | 값 |
| --- | --- |
| exporter | `postgres-exporter:v0.17.1`, 127.0.0.1:19187 |
| Prometheus job | `postgres` |
| 지표 | `pg_up`, 연결·DB 크기·cache hit·tuple·lock |
| 쿼리 통계 | DB별 `pg_stat_statements` |
| 실행 계획 | 200ms 초과 `auto_explain` 로그 |
| 상위 쿼리 | `make pg-stat LIMIT=10` |
| 대시보드 | Grafana `AIOps / PostgreSQL` |
| 알림 | `PostgresDown`·연결 80%·cache hit·DB 1GB |

애플리케이션 HikariCP 지표는 앱 풀만 보여 준다. DB 서버 관측은 `postgres_exporter`와 `pg_stat_statements`를 함께 사용한다.

DB 지표와 앱 Hikari 지표는 서로 다른 계층이다. 장애 분석 시 두 계층을 함께 비교한다.

### Redis Sentinel

| 항목 | 값 |
| --- | --- |
| master | `redis:6379` |
| replica | `redis-replica` |
| Sentinel | 3개, quorum 2 |
| tool-runtime URI | `redis-sentinel://.../0#mymaster` |
| 승격 | 7초 |
| 확인 | `sentinel get-master-addr-by-name mymaster` |
| 로그 | Sentinel `+switch-master` |

Sentinel은 master 장애 시 replica를 승격한다. 비동기 복제이므로 승격 직전 쓰기 손실 가능성을 함께 본다.

### Span metrics

| 항목 | 값 |
| --- | --- |
| connector | OTel `spanmetrics` |
| exporter | Prometheus 8889, job `otel-spanmetrics` |
| 지표 | `traces_span_metrics_calls_total`, `..._duration_milliseconds_*` |
| 차원 | `service_name`·`span_name`·`span_kind`·`status_code` |
| dashboard | Grafana `AIOps / Trace span metrics` |
| 검증 | `infra/otel/README.md` |

trace에서 파생한 RED 지표다. 기존 HTTP 서버 지표와 별도로 내부 span·DB·LLM 호출을 본다.

### 인프라 증거 캡처

Grafana 지표·Tempo trace 실제 화면을 PNG로 남긴다. 절차·보안·한계는 `docs/guides/evidence-capture.md`, 실행은 `make evidence-capture`.

### PostgreSQL 백업

| 항목 | 값 |
| --- | --- |
| 백업 | `postgres-backup`, 6시간 |
| 대상 | chat·orchestrator·usage |
| 보관 | 7개 |
| 복원 검증 | `make pg-restore-check` |
| 기록 | `manifest.json` sha256 |
| 결정 | ADR-0055 |

백업 존재만으로 복구 가능성을 보장하지 않는다. 최신 dump의 임시 DB 복원과 table 수 비교를 함께 수행한다.

### OTel Tempo 큐

| 항목 | 값 |
| --- | --- |
| file_storage | `/output/queue` |
| queue_size | 1000 |
| retry | 최대 300초 |
| 지표 | `otelcol_exporter_queue_size` |
| 알림 | `OtelExporterQueueHigh`, `OtelExporterFailedSpans` |

Tempo 일시 장애 중 trace 조회용 span을 디스크 큐에 보관한다. file exporter·spanmetrics는 별도 유지.

### PostgreSQL 백업 상태

| 항목 | 값 |
| --- | --- |
| exporter | `postgres-backup-exporter`, 19188 |
| 지표 | 마지막 성공·age·DB 크기·파일 수 |
| 알림 | `PostgresBackupStale`(8h), `PostgresBackupMissing` |
| scrape | Prometheus `postgres-backup` |

백업 파일 존재만이 아니라 마지막 성공 시각과 나이를 감시한다.

### PostgreSQL 백업 암호화

| 항목 | 값 |
| --- | --- |
| 형식 | age X25519, `.dump.age` |
| 공개 키 | `AGE_PUBLIC_KEY` |
| 개인 키 | `~/.aiops/age.key` |
| 복원 | `make pg-restore-check` |
| 결정 | ADR-0059 |

백업 dump는 평문으로 저장하지 않는다. 키 분실 시 복구 불가.
