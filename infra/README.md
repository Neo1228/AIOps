# infra: target 로컬 실험 환경

장애 대상 시스템(target)의 Docker Compose 구성, Floci(AWS 에뮬레이터) 초기화 스크립트, PostgreSQL 초기화 SQL, 분석 시스템 저장소(`intelligence-db`, 대상과 별도 컨테이너). 근거: `docs/architecture/target-system.md`, ADR-0002, ADR-0013.

## 파일

| 경로 | 내용 |
|---|---|
| `compose.yaml` | 프로젝트 이름 `aiops`. PostgreSQL(대상), Floci, llm-provider, Spring Boot 서비스 5개, 관측(OTel Collector, Prometheus, Grafana), 분석 DB(`intelligence-db`) |
| `postgres/init/01-databases.sql` | 대상 서비스별 DB·사용자 생성(chat, orchestrator, usage). 볼륨 최초 생성 시 1회 실행. 분석 DB 미포함 |
| `aws/init/ready.d/01-aiops-target-resources.sh` | SQS 큐와 SSM 파라미터 생성. Floci ready 단계 훅, 재실행 안전 |
| `otel/collector.yaml` | OTel Collector: OTLP 수신 → `otel/output/traces.jsonl`(file exporter) + `debug` exporter, 자체 지표 :8888 (ADR-0005) |
| `otel/output/` | trace 출력 디렉터리 (gitignore, `.gitkeep`만 추적) |
| `prometheus/prometheus.yml` | 서비스 5개 `/actuator/prometheus`와 Collector 자체 지표 scrape, 주기 15s |
| `grafana/provisioning/`, `grafana/dashboards/target-system.json` | Prometheus 데이터소스(uid `prometheus`)와 대시보드 1개 프로비저닝 |

## 구성 요소

| 서비스 | 호스트 포트 | 헬스체크 | 의존 |
|---|---|---|---|
| `postgres` | 127.0.0.1:5432 | `pg_isready` (TCP) | — |
| `intelligence-db` | 127.0.0.1:5433 | `pg_isready` (TCP) | — (대상 서비스 의존 0건) |
| `floci` | 127.0.0.1:4566 | 초기화 결과 큐·파라미터 조회 | — |
| `llm-provider` | 127.0.0.1:8090 | `GET /health` (프로세스 생존 기준, Ollama 상태 무관) | 호스트 Ollama (compose 외부) |
| `chat-api` | 127.0.0.1:8080 | `GET /actuator/health` | postgres, floci, agent-orchestrator |
| `agent-orchestrator` | 127.0.0.1:8081 | `GET /actuator/health` | postgres, floci, usage-service, llm-gateway, tool-runtime |
| `llm-gateway` | 127.0.0.1:8082 | `GET /actuator/health` | floci, llm-provider |
| `usage-service` | 127.0.0.1:8083 | `GET /actuator/health` | postgres, floci |
| `tool-runtime` | 127.0.0.1:8084 | `GET /actuator/health` | floci, evidence-capture |
| `evidence-capture` | 127.0.0.1:8092 | `GET /health` | grafana |
| `otel-collector` | 127.0.0.1:4317(gRPC), 127.0.0.1:4318(HTTP) | — (distroless, 셸 부재) | — |
| `prometheus` | 127.0.0.1:19090 | — | 서비스 5개 (scrape 실패는 `up == 0`으로 표시) |
| `grafana` | 127.0.0.1:13000 (익명 Viewer) | — | prometheus |

- 서비스 이미지 빌드 컨텍스트: `../target-system`, Dockerfile: `services/<service>/Dockerfile`
- 서비스 헬스체크: bash `/dev/tcp` 기반 HTTP 요청. JRE 이미지의 curl·wget 유무와 무관
- `depends_on`: 서비스 간 전부 `condition: service_healthy`. 관측 컨테이너는 서비스 기동 조건 밖 (Collector 부재 시 서비스는 span 내보내기 실패 경고만 기록)
- Prometheus·Grafana 호스트 포트 19090·13000: 기본값 9090·3000을 쓰는 다른 로컬 스택과 충돌 회피

## 서비스 환경 변수

| 변수 | 대상 | 값 |
|---|---|---|
| `AGENT_ORCHESTRATOR_BASE_URL` | chat-api | `http://agent-orchestrator:8081` |
| `USAGE_SERVICE_BASE_URL` | agent-orchestrator | `http://usage-service:8083` |
| `LLM_GATEWAY_BASE_URL` | agent-orchestrator | `http://llm-gateway:8082` |
| `TOOL_RUNTIME_BASE_URL` | agent-orchestrator | `http://tool-runtime:8084` |
| `EVIDENCE_CAPTURE_BASE_URL`, `EVIDENCE_CAPTURE_TOKEN` | tool-runtime | `http://evidence-capture:8092`, `local-capture-token` |
| `LLM_PROVIDER_BASE_URL` | llm-gateway | `http://llm-provider:8090` |
| `SPRING_DATASOURCE_URL`, `_USERNAME`, `_PASSWORD` | chat-api, agent-orchestrator, usage-service | `jdbc:postgresql://postgres:5432/<db>`, 사용자·비밀번호는 DB 이름과 동일 |
| `AWS_ENDPOINT_URL`, `AWS_REGION`, `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` | 서비스 5개 | `http://floci:4566`, `us-east-1`, `test`, `test` |
| `LLM_PROVIDER_UPSTREAM_BASE_URL` | llm-provider | 기본값 `http://host.docker.internal:11435/v1` |
| `LLM_PROVIDER_MODEL_MAP` | llm-provider | 기본값 `aiops-chat-small=qwen2.5:1.5b,aiops-chat-large=qwen2.5:3b` |
| `LLM_PROVIDER_UPSTREAM_TIMEOUT_SECONDS` | llm-provider | 기본값 `9`. 호출 측 llm-gateway read timeout(10s) 아래 값 |
| `LLM_PROVIDER_DEFAULT_SEED` | llm-provider | 기본값 `42`. 요청에 seed 존재 시 요청값 우선, temperature 기본 0 |
| `LLM_PROVIDER_DROP_HOLD_SECONDS` | llm-provider | 기본값 `120`. 응답 유실 주입 시 무응답 유지 시간 |
| `LLM_PROVIDER_FAULT_SEED` | llm-provider | 장애 주입 비율 난수 seed. 미지정 시 무작위 |

## 로컬 모델 (Ollama)

`llm-provider`: 모델 별칭(`aiops-chat-small`, `aiops-chat-large`)을 호스트 Ollama 모델로 매핑하는 프록시. Ollama는 compose 밖 호스트에서 직접 실행 (Apple Silicon GPU 사용).

### 준비 절차 (최초 1회)

| 순서 | 명령 | 비고 |
|---|---|---|
| 1 | `brew install ollama` | macOS |
| 2 | `make llm-up` | 실험 시에만 기동(`tools/ollama.sh`, pid·로그는 `~/.local/state/aiops/`), 종료는 `make llm-down`. 상주 서비스(`brew services`)·데스크톱 앱 미사용. 공용 pidfile 밖 인스턴스가 포트를 점유하면 기동 실패(exit 4)·종료 대상 제외(채택: `AIOPS_ADOPT_OLLAMA=1`). 배치 사용 중이면 종료 거부(exit 5, 강제: `AIOPS_FORCE_LLM_DOWN=1`) |
| 3 | `ollama pull qwen2.5:1.5b` | `aiops-chat-small` 대상 |
| 4 | `ollama pull qwen2.5:3b` | `aiops-chat-large` 대상 |
| 5 | `curl -s http://localhost:11435/v1/models` | 두 모델 표시 확인 |
| 6 | `curl -s http://localhost:8090/health/upstream` | compose 기동 후. `{"status":"UP","missing_models":[]}` 확인 |

- Linux 호스트: Ollama 기본 바인딩 127.0.0.1 → 컨테이너 접근 불가. `OLLAMA_HOST=0.0.0.0 ollama serve` 필요
- 모델 교체: `LLM_PROVIDER_MODEL_MAP` 변경 후 `llm-provider` 재기동

### 업스트림 미가동 시 증상

| 상황 | `llm-provider` 응답 | 엣지(chat-api) 응답 |
|---|---|---|
| Ollama 미실행 | `/v1/chat/completions` 502 `upstream_unavailable`, `/health/upstream` 503 `DOWN` | 502·503 `UPSTREAM_UNAVAILABLE` |
| 모델 미설치 | Ollama 404 오류 본문 그대로 전달, `/health/upstream` 503 + `missing_models` | `UPSTREAM_UNAVAILABLE` (llm-gateway 변환 기준) |
| Ollama 응답 지연 9초 초과 (`LLM_PROVIDER_UPSTREAM_TIMEOUT_SECONDS`) | 504 `upstream_timeout` | llm-provider 9초 상한이 llm-gateway read timeout(10초)보다 먼저 발생, 504 `UPSTREAM_TIMEOUT` |

- `/health`는 Ollama 상태와 무관하게 UP → compose 기동 자체는 성공

### 장애 주입 (`/admin/faults`, TTL 필수)

| 필드 | 적용 시점 | 효과 |
|---|---|---|
| `latency_ms` | 업스트림 호출 전 | 지정 시간 지연 |
| `error_rate` | 업스트림 호출 전 | 비율만큼 503, 업스트림 호출 생략 |
| `drop_response_rate` | 업스트림 호출 후 | 업스트림 호출(토큰 소비) 실제 수행, 응답 미반환 상태로 `LLM_PROVIDER_DROP_HOLD_SECONDS` 유지 → 호출자 read timeout |

```sh
curl -s -X PUT localhost:8090/admin/faults -H 'Content-Type: application/json' \
  -d '{"latency_ms": 15000, "ttl_seconds": 120}'
curl -s localhost:8090/admin/faults
curl -s -X DELETE localhost:8090/admin/faults
```

### usage-service 커넥션 점유 (`/admin/faults/db-connection-hold`, TTL 필수)

메커니즘 `db.connection-hold` (ADR-0012). Compose `usage-service`만 활성(`AIOPS_TARGET_USAGESERVICE_FAULTINJECTION_ENABLED=true`), 기본값은 비활성(404).

| 필드 | 범위 | 효과 |
|---|---|---|
| `connections` | 1~현재 풀 최대 크기(`db-max-pool-size`, 기본 10, SSM 실행 중 변경 반영) | Hikari 풀 `usage-db`에서 커넥션 N개를 트랜잭션 없이 보유. 나머지 요청은 커넥션 대기(`hikaricp_connections_pending`), 30s 후 획득 timeout(`hikaricp_connections_timeout_total`, 500 `INTERNAL_ERROR`) |
| `ttl_seconds` | 1~1800 | 만료 시 자동 반환. `DELETE`·프로세스 종료 시에도 반환 |

```sh
curl -s -X PUT localhost:8083/admin/faults/db-connection-hold -H 'Content-Type: application/json' \
  -d '{"connections": 10, "ttl_seconds": 120}'
curl -s localhost:8083/admin/faults/db-connection-hold
curl -s -X DELETE localhost:8083/admin/faults/db-connection-hold
```

- 반영: usage-service 이미지 재빌드 필요 (`docker compose -f infra/compose.yaml up -d --build usage-service`)

## AWS 리소스 (Floci)

허용 서비스: SQS, SSM Parameter Store만 (ADR-0002).

### SQS

| 큐 | 용도 | 속성 |
|---|---|---|
| `model-usage-events` | `ModelUsageRecorded` 이벤트 전달 (llm-gateway → usage-service) | VisibilityTimeout 30초, RedrivePolicy maxReceiveCount 5 |
| `model-usage-events-dlq` | 5회 수신 후 미처리 메시지 격리 | VisibilityTimeout 30초 |

### SSM Parameter Store

경로 규칙: `/aiops/target/<service>/<kebab-key>`, 타입 `String`. timeout 초기값 근거: `docs/guides/design-conventions.md` §6.

| 파라미터 | 초기값 | 대상 호출 |
|---|---|---|
| `/aiops/target/chat-api/agent-orchestrator-read-timeout` | `100s` | chat-api → agent-orchestrator |
| `/aiops/target/agent-orchestrator/agent-run-timeout` | `90s` | Agent Run 전체 |
| `/aiops/target/agent-orchestrator/usage-service-read-timeout` | `2s` | agent-orchestrator → usage-service |
| `/aiops/target/agent-orchestrator/llm-gateway-read-timeout` | `12s` | agent-orchestrator → llm-gateway |
| `/aiops/target/agent-orchestrator/tool-runtime-read-timeout` | `70s` | agent-orchestrator → tool-runtime |
| `/aiops/target/llm-gateway/llm-provider-read-timeout` | `10s` | llm-gateway → LLM 제공자 |
| `/aiops/target/usage-service/db-max-pool-size` | `10` | usage-service DB 커넥션 풀 최대 크기 |
| `/aiops/target/usage-service/reservation-ttl` | `5m` | usage-service 쿼터 예약 유효 시간 (기동 시 1회 조회) |

- 기존 파라미터 존재 시 값 유지: 실험 중 `put-parameter --overwrite` 변경분 보존
- 초기화 실패 시 Floci 종료 (fail-fast)
- 반영 시점: `chat-api/agent-orchestrator-read-timeout`과 `reservation-ttl`은 서비스 기동 시 1회 조회(변경 반영에 재기동 필요). agent-orchestrator의 `usage-service-read-timeout`·`llm-gateway-read-timeout`·`tool-runtime-read-timeout`과 llm-gateway의 `llm-provider-read-timeout`은 5s 주기로 재조회해 실행 중 반영. `/aiops/target/usage-service/db-max-pool-size`는 usage-service가 5s 주기로 조회해 실행 중 Hikari 풀에 반영 (허용 범위 1~50, 범위 밖은 현재 값 유지). 기동 시 값은 애플리케이션 속성 `aiops.target.usage-service.db-max-pool-size`(기본 10, 환경 변수 `AIOPS_TARGET_USAGESERVICE_DBMAXPOOLSIZE`). 상세: `docs/architecture/target-system.md` §9

## usage-service DB 스키마와 워크스페이스 시드

- 스키마: usage-service 기동 시 Flyway 적용 (`target-system/services/usage-service/src/main/resources/db/migration/`, ADR-0004). 이력 테이블 `flyway_schema_history`
- 시드(`V2__seed_workspaces.sql`): 실험용 워크스페이스 쿼터. 기간 2026-01-01 ~ 2027-01-01 UTC

| workspace_id | `limit_tokens` | 용도 |
|---|---|---|
| `00000000-0000-4000-8000-000000000001` | 100,000,000 | 기본 워크스페이스. 일반 대화·부하 실험 |
| `00000000-0000-4000-8000-000000000002` | 1,000 | 소량 한도 워크스페이스. 쿼터 소진 경로(`429 QUOTA_EXCEEDED`) 확인 |

```sh
curl -s localhost:8083/v1/workspaces/00000000-0000-4000-8000-000000000001/quota
curl -s -X POST localhost:8083/v1/quota-reservations -H 'Content-Type: application/json' \
  -H "Idempotency-Key: $(uuidgen)" \
  -d '{"workspace_id":"00000000-0000-4000-8000-000000000002","run_id":"'"$(uuidgen)"'","requested_tokens":1001}'
```

확정 사용량 초기화(실험 간 상태 정리). `reserved_tokens`는 RESERVED 예약 합계와의 일치를 위해 유지:

```sh
docker compose -f infra/compose.yaml exec postgres psql -U usage -d usage \
  -c "UPDATE token_quota SET used_tokens = 0, version = version + 1, updated_at = now()"
```

- DB 통합 테스트: `make test-integration` (선행 `make up`). 테스트는 무작위 워크스페이스 생성 후 삭제, 시드 행 미변경

## agent-orchestrator DB 스키마와 에이전트 시드

- 스키마: agent-orchestrator 기동 시 Flyway 적용 (`target-system/services/agent-orchestrator/src/main/resources/db/migration/`, ADR-0008). Run·Step·상태 이력 테이블
- 시드(`V2__seed_agent_definitions.sql`): 실험용 에이전트 정의. 모델·한도 값은 가정

| agent_id | 이름 | 허용 툴 | `max_steps` | 예약 토큰 |
|---|---|---|---|---|
| `00000000-0000-4000-8000-000000000101` | `assistant-basic` | `calculator`, `knowledge_search`, `current_time`, `mcp_catalog_*` 4종, `latest_evidence` | 6 | 4,000 |
| `00000000-0000-4000-8000-000000000102` | `assistant-plain` | 미해당 | 1 | 2,000 |

```sh
curl -s -X POST localhost:8081/v1/agent-runs -H 'Content-Type: application/json' \
  -H "Idempotency-Key: $(uuidgen)" \
  -d '{"workspace_id":"00000000-0000-4000-8000-000000000001","agent_id":"00000000-0000-4000-8000-000000000101",
       "conversation_id":"'"$(uuidgen)"'","message_id":"'"$(uuidgen)"'",
       "input_messages":[{"role":"USER","content":"What is 1234 * 5678?"}]}'
```

- 소량 한도 워크스페이스(`...0002`, 1,000 토큰)는 두 에이전트 모두 예약 토큰 초과 → `429 QUOTA_EXCEEDED`(Run `REJECTED`)
- DB 통합 테스트: `make test-integration`. 테스트는 무작위 워크스페이스의 Run만 생성 후 삭제, 시드 행 미변경

## 분석 DB (`intelligence-db`)

Incident Intelligence 저장소(ADR-0013). 대상 `postgres`와 다른 컨테이너·볼륨(`intelligence-db-data`), 같은 이미지 `postgres:17` (ROADMAP P3-00).

| 항목 | 값 |
| --- | --- |
| 분리 근거 | 공유 PostgreSQL에서 분석 작업과 실험 실행 시간 중첩 → 원인 미상 504 구간 무효 실행 14회 (EXP-0008 2회차). 분석 부하의 대상 DB 교란 가능성 제거 |
| 주소 | `postgresql://intelligence:intelligence@localhost:5433/intelligence` (`INTELLIGENCE_DATABASE_URL` 기본값) |
| 사용자 | 이미지 초기화 변수(`POSTGRES_USER`·`POSTGRES_DB`)로 `intelligence` 사용자·DB 생성. 로컬 실험 전용 고정 비밀번호 |
| 단독 기동 | `make intel-db` (대상 시스템 미기동 상태의 분석·Python 통합 테스트) |
| 초기화 | `docker compose -f infra/compose.yaml rm -sf intelligence-db && docker volume rm aiops_intelligence-db-data` (대상 볼륨 무관) |

기존 환경 전환(대상 `postgres`의 `intelligence` DB 사용 이력 존재 시, 1회):

| 순서 | 명령 | 비고 |
| --- | --- | --- |
| 1 | `make up` | `intelligence-db` 생성(빈 DB). 대상 볼륨의 기존 `intelligence` DB 유지(init SQL은 볼륨 최초 생성 시만 실행) |
| 2 | `docker compose -f infra/compose.yaml exec -T postgres pg_dump -U postgres -d intelligence -Fc \| docker compose -f infra/compose.yaml exec -T intelligence-db pg_restore -U intelligence -d intelligence --no-owner --no-privileges` | 전체 스키마 이전(검토 기록 포함). 대안: 빈 DB에 `make intel ARGS="ingest …"`부터 재실행(실행 산출물 기반 재현 가능, 담당자 검토 기록은 재입력) |
| 3 | `docker compose -f infra/compose.yaml exec <서비스> psql -U <사용자> -d intelligence -c 'ANALYZE' -c 'SELECT schemaname, relname, n_live_tup FROM pg_stat_user_tables ORDER BY 1, 2'` | `postgres`(사용자 `postgres`)·`intelligence-db`(사용자 `intelligence`) 결과의 행 수 일치 확인 |
| 4 | (선택) `docker compose -f infra/compose.yaml exec postgres psql -U postgres -c 'DROP DATABASE intelligence' -c 'DROP USER intelligence'` | 확인 후 대상 DB에서 제거. 새 볼륨에는 미생성 |

## 관측 (OTel Collector, Prometheus, Grafana)

근거: ADR-0005(trace 저장 L0), ADR-0011(계측 방식). 이름 규칙: `docs/guides/design-conventions.md` §7. 사용 절차: `docs/guides/observability.md`.

| 대상 | 위치·조회 |
|---|---|
| trace | `infra/otel/output/traces.jsonl` (OTLP JSON, 한 줄 = 내보내기 1회). 트리 출력: `python3 experiments/tools/trace_check.py infra/otel/output/traces.jsonl --list` |
| trace 콘솔 | `docker compose -f infra/compose.yaml logs otel-collector` (`debug` exporter, 요약 수준) |
| 지표 | <http://127.0.0.1:19090> (Prometheus), 대상 상태 `GET /api/v1/targets` |
| 대시보드 | <http://127.0.0.1:13000> → AIOps / "AIOps target 서비스 개요" (익명 Viewer, 편집 불가: 변경은 JSON 파일 수정) |

- Collector 제외 span: `/actuator/*` HTTP 요청(헬스체크·scrape), `/admin/*`(장애 주입 Admin API)와 빈 SQL(커넥션 검증) span. 제외 건수는 Collector 자체 지표로 확인
- 출력 디렉터리 쓰기 권한: Collector 컨테이너 사용자 uid 10001. Linux 호스트(바인드 마운트 소유자 유지)에서는 최초 1회 `chmod a+w infra/otel/output`. macOS(colima virtiofs, Docker Desktop)는 불필요
- 실행별 보관: `infra/otel/output/traces.jsonl`은 누적·회전 파일(256 MB × (1 + 백업 3)). 실험 실행기가 실행 종료 시 실행 구간 span만 `experiments/runs/<run_id>/traces.jsonl.gz`로 추출 (ADR-0014). 기존 실행 보충: `experiments/tools/extract_run_traces.py`

## 확인 명령

호스트 AWS CLI 기준. 자격 증명 `test`/`test`, 리전 `us-east-1`.

```sh
export AWS_ACCESS_KEY_ID=test AWS_SECRET_ACCESS_KEY=test AWS_DEFAULT_REGION=us-east-1
aws --endpoint-url http://localhost:4566 sqs list-queues
aws --endpoint-url http://localhost:4566 sqs get-queue-attributes \
  --queue-url http://localhost:4566/000000000000/model-usage-events --attribute-names All
aws --endpoint-url http://localhost:4566 ssm get-parameters-by-path --path /aiops/target --recursive
docker compose -f infra/compose.yaml exec floci aws sqs list-queues   # 컨테이너 내부 CLI
```

구성 검증과 상태 조회:

```sh
docker compose -f infra/compose.yaml config -q
docker compose -f infra/compose.yaml ps
```

## 확장 절차

### 새 서비스

| 순서 | 작업 |
|---|---|
| 1 | `contracts/http/<service>.openapi.yaml` 작성 (계약 우선) |
| 2 | `compose.yaml`에 서비스 추가: `x-java-service` 병합, build, ports(`127.0.0.1:<port>:<port>`), `*aws-env` 병합 |
| 3 | 헬스체크 test의 포트 수정 |
| 4 | 호출하는 서비스 environment에 `<SERVICE>_BASE_URL`, depends_on에 `service_healthy` 조건 추가 |
| 5 | DB 필요 시 `postgres/init/01-databases.sql`에 DB·사용자 추가, `SPRING_DATASOURCE_*` 지정, `docker compose -f infra/compose.yaml down -v` 후 재기동 |

### 새 SQS 큐

| 순서 | 작업 |
|---|---|
| 1 | 이벤트 계약 `contracts/events/<event-name>.v<N>.schema.json` 작성 |
| 2 | `01-aiops-target-resources.sh`의 `QUEUES`에 DLQ, 원본 큐 순서로 한 줄씩 추가 |
| 3 | 이 문서 SQS 표 갱신 |

### 새 SSM 파라미터

| 순서 | 작업 |
|---|---|
| 1 | 이름 결정: `/aiops/target/<service>/<kebab-key>` |
| 2 | `01-aiops-target-resources.sh`의 `PARAMETERS`에 `"<이름> <값>"` 한 줄 추가 |
| 3 | 이 문서 SSM 표 갱신, timeout이면 timeout 예산(하위 합 < 상위) 재확인 |

- V8: `assistant-basic`에 `mcp_catalog_*` 4종 허용. 외부 MCP 서버 미설정 시 툴 목록에서 제외.
- V9: `assistant-basic`에 `latest_evidence` 허용. 증거 manifest 조회, 이미지 렌더링은 chat-api UI 담당 (ADR-0061).

## Redis

- tool-runtime 멱등 기록 공유: `redis:7.4-alpine`, 127.0.0.1:6379, AOF, 단일 인스턴스(ADR-0046, Sentinel·replica 폐지 ADR-0081)
- tool-runtime `REDIS_URI=redis://redis:6379`
- 키 prefix `aiops:tool-runtime:idempotency:`

## Tempo

- trace 조회 저장소: `grafana/tempo:2.6.1`, 127.0.0.1:3200, ADR-0045
- Collector가 file exporter와 Tempo에 동시 기록
- 운영·조회·한계: `infra/tempo/README.md`
- Redis 포트 6379, `appendonly yes`, `redis-data` 볼륨
- 툴 실행 멱등 키 prefix `aiops:tool-runtime:idempotency:`
- 같은 키 2회 요청은 같은 invocation_id, 키 TTL 10분
- Redis health는 `/actuator/health`에 `redis` 컴포넌트로 노출
- Redis 장애 시 툴 실행 503 `UPSTREAM_UNAVAILABLE`
- tool-runtime은 Redis health DOWN이어도 기동
- Compose healthcheck `redis-cli ping`
- 스모크: `make redis-smoke`
- Redis 키 확인: `docker exec aiops-redis-1 redis-cli --scan --pattern 'aiops:tool-runtime:idempotency:*'`
- Redis 장애·다중 인스턴스 부하 측정은 후속
- Redis 비밀번호·TLS는 로컬 범위 밖
- AOF 복구 시간 미측정
- maxmemory·eviction 정책 미설정
- 멱등 기록 JSON 직렬화, 암호화 0건

## Alloy

- 로그 수집: `grafana/alloy:v1.8.3`, 127.0.0.1:12345, ADR-0049
- Docker socket 읽기 전용, Compose 프로젝트 `aiops` 라벨
- `service`·`container`·`stream` 라벨, Loki push
- 설정: `infra/alloy/config.alloy`
- 상태: `alloy-data`
- 검증: `alloy fmt`, `make alloy-smoke`
- 메모리 125.6MiB, 수집 지연 0.45~1.064초
- Promtail·`promtail-positions` 제거
