---
id: ADR-0011
title: 서비스 계측 — OpenTelemetry Java agent 자동 계측 + GenAI·SQS 수동 span, llm-provider는 OTel 공식 FastAPI·httpx 계측
status: accepted
tech: []
date: 2026-11-27
phase: P0
supersedes:
---

## 문제

- P0-11 완료 조건: 메시지 1건의 trace에서 chat-api → agent-orchestrator → usage-service·llm-gateway·tool-runtime 연결, SQS 발행 → 소비 연결 (ROADMAP P0-11, target-system.md §8)
- 서비스 간 호출 수단: JDK HttpClient(서비스 공통 `JdkHttpClients`), DB: JDBC(HikariCP), 큐·설정: AWS SDK v2(SQS, SSM), 서버: Spring MVC 7 (Spring Boot 4.2)
- 이름 규칙: HTTP `{method} {route}`, GenAI `invoke_agent`·`chat`·`execute_tool`, SQS `send`·`process model-usage-events` (design-conventions §7.1)

## 기존 방식

- 계측 부재. `traceparent`는 수신 값을 하위 HTTP 헤더·SQS 메시지 속성으로 그대로 전달(orchestrator·llm-gateway)만 수행 → span 미생성, 부모 연결 불가
- 상태 이력 `trace_id` 컬럼 존재, 값 미기록. 오류 응답 `trace_id` 항상 null. 로그는 평문

## 측정 근거

같은 조건 실측 (2026-11-27, 계측 외 코드 동일 = main `96e5611`, 서비스 5개 호스트 실행 + Collector file exporter, 메시지 1건). 원시 데이터: `experiments/runs/p0-11-instrumentation-20261127/` (gitignore, 로컬 보관)

| 항목 | (2) Spring Boot 4 Micrometer Tracing + OTLP (`spring-boot-starter-opentelemetry`) | (3) OpenTelemetry Java agent 2.34.0 |
| --- | --- | --- |
| Spring MVC 서버 span | 생성. 이름 `http post /v1/agent-runs` (Micrometer 규칙, semconv 불일치) | 생성. `POST /v1/agent-runs` (semconv) |
| JDK HttpClient 클라이언트 span·전파 | 미생성, `traceparent` 미주입 → 서비스마다 별도 trace (메시지 1건 = 루트 span 1개짜리 trace 6개) | 생성 `POST`, 전파 정상 (부모 누락 0건) |
| JDBC span | 미생성 | 생성 `SELECT agent_run` 등 |
| AWS SDK span | 미생성 | 생성. SQS `model-usage-events publish`·`process`(구 messaging 이름), 발행·소비 trace 분리(X-Ray 전파기 기본값) |
| 코드 변경 | 의존성 1줄, 추가로 HttpClient 래핑(4곳)·JDBC·SQS 수동 계측 필요 | 0줄 (실행 인자 `-javaagent`) |
| 원시 파일 | `micrometer.jsonl` | `agent-baseline.jsonl`, `agent-tree.txt` |

- (1) 수동 OTel API만: (2)보다 자동 범위가 좁음(서버 span도 직접 구현) → (2)의 결과가 상한. 별도 실행 생략
- 채택 구성 결과(agent + 수동 GenAI·SQS span): 메시지 1건 trace 79 span, 부모 누락 0건, 서비스 5개 경유, SQS `send` → `process` 같은 trace (`tool-tree.txt`, `final-tree.txt`, `python3 experiments/tools/trace_check.py ... --strict` 종료 코드 0)

## 요구사항

- HTTP·SQS 경계 부모 링크 누락 0건 (ADR-0005)
- span 이름 semconv 일치, GenAI·SQS 이름은 design-conventions §7.1
- 업무 코드 변경 최소: 관측은 장식(decorator)·하위 클래스·설정 클래스로 분리
- 지표는 Prometheus `/actuator/prometheus` scrape 유지 (실험 실행기 스냅숏 경로 불변)
- 게이트 기술 미사용 (`GATED_TECH`에 OpenTelemetry 미포함, ADR-0001 초기 채택 기술)

## 단계 검토

| 항목 | 내용 |
| --- | --- |
| 현재 단계 | Java 계측 L2: OpenTelemetry Java agent 자동 계측 + 수동 OTel API span(GenAI, SQS 발행·소비). 지표는 Micrometer 유지 |
| 하위·대체 기술과 검토한 대안 | 하위 L0, 수동 OTel API만: HttpClient·JDBC·서버 span 전부 직접 구현 필요, 코드 변경량 최대 → 기각. 하위 L1, Micrometer Tracing + OTLP: 실측에서 HTTP 서버 span만 생성, JDK HttpClient 전파 부재로 부모 링크 누락(서비스 간 연결 0건). 보완하려면 `MicrometerHttpClient` 래핑과 JDBC 계측 라이브러리 추가 필요, 이름 규칙도 별도 convention 필요 → 기각. 대체, agent의 SQS 계측만 사용: 이름이 구 규칙(`model-usage-events publish`), 발행·소비 trace 분리 → SQS span은 수동 |
| 상향 조건 | 미해당(최상위 자동 계측). 재검토 조건: agent가 messaging semconv 새 이름(`send {destination}`)을 기본 지원하면 수동 SQS span 제거 검토. agent 기동 지연·메모리의 실험 지표 영향 측정 시 L1 + 수동 래핑으로 하향 검토 |

## 기술 후보

| 후보 | 장점 | 단점 | 측정 결과 |
| --- | --- | --- | --- |
| OpenTelemetry Java agent 2.34.0 (선택) | MVC·HttpClient·JDBC·AWS SDK 자동, semconv 이름, 로그 MDC `trace_id`·`span_id` 자동 | 실행 인자·jar 배포 필요, SQS 이름 구 규칙, 기동 시 바이트코드 변환 | 위 표, 부모 누락 0건 |
| Micrometer Tracing + OTLP | Spring Boot 기본 구성, 의존성 1줄 | HttpClient·JDBC·AWS SDK 미계측 | 서버 span만, 서비스 간 연결 0건 |
| 수동 OTel API만 | 의존성 최소 | 구현량 최대 | 미측정 (L1 결과가 상한) |
| llm-provider: opentelemetry-instrumentation-fastapi·httpx (선택) | 서버 span·업스트림 span·W3C 수신·주입 자동, 구현 코드 최소 | 공식 패키지 4개(sdk, exporter-otlp-proto-http, instrumentation-fastapi·httpx)와 전이 의존 추가 | 단위 테스트(in-memory exporter)로 부모 연결 확인 |
| llm-provider: 수동 span (미들웨어·httpx 훅) | 의존성 최소(SDK·exporter만) | semconv 속성 직접 유지, 구현·검증 코드 증가 | 미측정 |

## 선정 이유

| 결정 | 근거 |
| --- | --- |
| agent 채택 | 하위 단계 실측에서 부모 링크 요구 미충족, agent는 코드 변경 0줄로 충족 |
| GenAI span 수동 | `invoke_agent`·`chat`·`execute_tool`은 업무 의미가 필요해 자동 계측 불가. orchestrator `ObservedAgentRunSaga`·`TracedModelClient`·`TracedToolClient`, tool-runtime `TracedTool` |
| SQS span 수동 | 이름 규칙(`send`·`process model-usage-events`)과 발행·소비 같은 trace 연결. 메시지 속성 `traceparent` = 발행 span (`TracedModelUsageEventPublisher`), 소비 시 부모 복원 (`SqsConsumerTracing`) |
| 지표 Micrometer 유지 | 실험 실행기의 `/actuator/prometheus` 스냅숏 유지. agent 지표 내보내기 비활성(`OTEL_METRICS_EXPORTER=none`). HTTP 서버 지표만 Spring `OpenTelemetryServerRequestObservationConvention`으로 `http.server.request.duration` 이름 통일 |
| llm-provider 공식 계측 | 수동 구현 대비 semconv 이름(`POST /v1/chat/completions`)·전파를 라이브러리가 보장. `OTEL_EXPORTER_OTLP_ENDPOINT` 미설정 시 no-op |
| `gen_ai.response.model` | llm-gateway 서버 span에 제공자 응답 헤더 `X-Upstream-Model` 값 기록(`ResponseModelRecordingProvider`). orchestrator `chat` span은 요청 별칭만 기록 |
| DB semconv 안정판 | `OTEL_SEMCONV_STABILITY_OPT_IN=database` (`db.query.text`, span 이름 `SELECT agent_run`) |

## 도입 결과

- 채택 구성 run: `experiments/runs/p0-11-instrumentation-20261127/final.jsonl`. 계산기 툴 호출 메시지 trace `f78a1de559d0a578c2c4d8abce289ba3`: 79 span, 부모 누락 0건, `invoke_agent assistant-basic` 아래 `chat aiops-chat-small` 2회와 `execute_tool calculator`(orchestrator → tool-runtime 같은 이름), `send model-usage-events` → `process model-usage-events`(usage-service) 연결
- 상태 이력 `trace_id` 기록 확인: `agent_run_status_history` 최근 행 3건의 `trace_id`가 같은 trace ID
- 오류 응답 `trace_id` 기록 확인 (504 응답 본문)
- Prometheus 대상 6개 `up`, Grafana 대시보드 프로비저닝 확인

## 트레이드오프

- 서비스 기동 시 agent jar(약 26MB) 적재와 바이트코드 변환. 기동 시간 영향 미측정
- agent의 SQS 계측 span(`model-usage-events publish`)이 수동 `send` span 아래 중복 기록
- 상태 이력 `trace_id`는 agent 부재 실행(단위 테스트, agent 없는 bootJar 직접 실행)에서 null

## 남은 한계

- `TracedModelUsageEventPublisher`는 발행 실패를 감지 못함(위임 대상이 예외 미전파) → `send` span 상태 항상 UNSET. 실패는 `messaging.client.sent.messages{error.type}`로 구분
- `http.client.request.duration` 지표 미노출 (Micrometer가 JDK HttpClient 미관측). 하위 호출 지연은 span과 `gen_ai.*` 지표로 대체
- agent의 SQS 수신 측 `model-usage-events process` span이 별도 루트로 남는지 장기 확인 필요

## 재현 조건

- 커밋: 이 ADR을 포함한 `feat/p0-11-observability` 브랜치. agent 버전 `target-system/gradle/libs.versions.toml`
- 비교 실행: 서비스 bootJar 5개를 호스트 실행(`java -javaagent:... -jar app.jar`), Collector `infra/otel/collector.yaml`, 메시지 1건 송신 후 `python3 experiments/tools/trace_check.py <traces.jsonl> --latest-root "POST /v1/conversations/{conversation_id}/messages" --follow-links --strict`
- Micrometer 비교: services 공통 의존성에 `spring-boot-starter-opentelemetry` 추가, `management.tracing.sampling.probability=1.0`, `management.opentelemetry.tracing.export.otlp.endpoint=http://localhost:4318/v1/traces`
