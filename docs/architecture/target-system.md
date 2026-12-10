# 장애 대상 시스템: 분산 AI 채팅·에이전트 플랫폼 (target)

> 근거: ADR-0002. 장애 재현용 실험 대상. 실험에 필요한 범위만 구현 (AGENTS.md R1).
> 이름 출처: `docs/guides/naming-reference.md` (상태·오류·관측 이름의 업계 용어 대조).

| 용어 | 범위 |
| --- | --- |
| **AIOps** | 프로젝트 전체 (저장소) |
| **target** | 장애 대상 시스템 (`target-system/`, 이 문서) |
| **Incident Intelligence** | 장애 분석 시스템 (`intelligence/`) |

문서·코드에서 세 용어 혼용 금지.

## 1. 구성

```mermaid
flowchart LR
    user[Load Generator] -->|"POST /v1/conversations/{id}/messages"| chat[chat-api :8080<br/>엣지]
    chat -->|POST /v1/agent-runs| orch["agent-orchestrator :8081<br/>오케스트레이션 사가(saga)"]
    orch -->|POST /v1/quota-reservations| usage[usage-service :8083]
    orch -->|POST /v1/model-invocations| lgw[llm-gateway :8082]
    orch -->|POST /v1/tool-executions| tools[tool-runtime :8084]
    tools -->|POST /v1/captures| evidence[evidence-capture :8092<br/>Playwright]
    lgw -->|POST /v1/chat/completions| llm[llm-provider :8090<br/>제공자 프록시 + 장애 주입]
    llm -->|OpenAI 호환 API| ollama[(Ollama :11435<br/>호스트 로컬 모델)]
    lgw -. ModelUsageRecorded .-> sqs[[SQS model-usage-events<br/>Floci :4566]]
    sqs -. consume .-> usage
    chat --- chatdb[(chat DB)]
    orch --- orchdb[(orchestrator DB)]
    usage --- usagedb[(usage DB)]
    lgw -. 설정 .-> ssm[[SSM Parameter Store<br/>Floci :4566]]
    orch -. 설정 .-> ssm
    usage -. 설정 .-> ssm
```

| 구성 요소 | 책임 | 소유 데이터 | 책임 밖 |
| --- | --- | --- | --- |
| `chat-api` | 엣지/BFF. 워크스페이스·대화·메시지 API, 입력 검증, 멱등성(Idempotency-Key), 맥락 문자 예산·추출 요약·대화별 요약 저장(ADR-0030), React·shadcn 채팅 UI(`/`, ADR-0064) 대화 목록·검색·페이지네이션·소프트 삭제·휴지통 복구·JSON 내보내기/가져오기·분기·계보·텍스트 첨부 사이드바·본문 검색, OpenAI 호환 `/v1/models`·`/v1/chat/completions` | chat DB: 대화, 메시지 | 에이전트 로직, LLM 직접 호출 |
| `agent-orchestrator` | Agent Run 실행. 쿼터 예약 → 모델 호출 → 툴 호출 → 반복 → 확정/보상. 툴 호출 2건 이상은 tool-runtime 일괄 API로 병렬 실행, 단건·예산 부족은 순차. assistant-basic은 외부 MCP 카탈로그 툴 4종 허용 (ADR-0043). Run·Step 상태 머신. `POST /v1/conversation-summaries`로 L2 대화 요약 | orchestrator DB: 에이전트 정의, Agent Run, Agent Step | 토큰 계산, 툴 구현 |
| `llm-gateway` | LLM 게이트웨이. 모델 별칭 → 배포 라우팅, 제공자 호출(timeout·재시도), 토큰 사용량 측정, 사용량 이벤트 발행 | 미보유 (설정은 SSM) | 쿼터 판단 |
| `usage-service` | 워크스페이스 토큰 쿼터. 예약·확정·해제, 사용량 이벤트 소비 | usage DB: 쿼터, 예약, 처리 이벤트 ID | 요청 흐름 조율 |
| `tool-runtime` | 툴 레지스트리와 실행. 멱등 기록은 Redis 공유 (ADR-0046). 허용 목록, 입력 스키마 검증, 실행 timeout. 실제 동작 툴: `calculator`(산술식 계산), `evaluate_expressions`(다건 산술식 계산), `knowledge_search`(번들 문서 키워드 검색), `current_time`, `latest_evidence`(증거 범위 조회), `capture_evidence`(실제 증거 캡처, ADR-0063). 툴 입력은 객체 배열·중첩 객체를 포함한 스키마 부분 집합으로 검증하며 `POST /v1/tools/{tool_name}/validate`로 실행 전 확인 가능. `POST /v1/tool-executions/batch`는 호출별 멱등 키로 최대 16건을 병렬 실행하고 요청 순서로 항목별 결과를 반환. MCP `POST /mcp`로 `tools/list`·`tools/call` 노출. 설정된 외부 MCP 서버 툴을 레지스트리로 가져오기 (ADR-0029) | 미보유 (문서 묶음은 이미지에 포함) | 툴 사용 판단 (오케스트레이터 담당) |
| `evidence-capture` | 에이전트 증거 캡처. Grafana dashboard와 Tempo trace를 Playwright Chromium으로 PNG 저장, `docs/evidence` 공유 (ADR-0063). `POST /v1/captures`, `/health` | PNG·evidence.json | 대상 시스템 비즈니스 로직 |
| `mcp-catalog` | 외부 MCP 카탈로그 서버. `catalog_search`(상태 포함)·`service_status`·`service_list`·`service_history` 툴, `catalog://services/<name>` 리소스, `service-overview` 프롬프트를 Streamable HTTP JSON-RPC로 제공. 상태는 Actuator health 2초 캐시, 서비스별 60표본 이력·가동률, `/metrics` Prometheus 지표 (ADR-0039·0042). `/mcp`는 선택적 bearer token·분당 요청 제한·감사 로그 (ADR-0041) | 메모리(정적 요약·상태 캐시) | 인증·동적 서비스 상태 |
| `llm-provider` | 외부 LLM 제공자 API. 모델 매핑(`model_aliases`), 결정성 기본값(temperature 0, seed) 주입, 장애 주입 Admin API. 실제 추론은 호스트 Ollama(업스트림)에 전달 (ADR-0003) | 메모리(장애 주입 상태) | 프롬프트 가공 |
| Ollama (호스트) | 로컬 모델 실행. 모델 별칭 `aiops-chat-small` → 업스트림 모델 `qwen2.5:1.5b`, `aiops-chat-large` → `qwen2.5:3b` (초기값) | 모델 파일 | — |
| PostgreSQL | 서비스별 DB (RDS 역할). **다른 서비스 DB 접근 금지** | — | — |
| Floci | AWS 에뮬레이터. Phase 0 사용 범위는 SQS, SSM | — | — |

| 구성 요소 | 포트 |
| --- | --- |
| chat-api | 8080 |
| agent-orchestrator | 8081 |
| llm-gateway | 8082 |
| usage-service | 8083 |
| tool-runtime | 8084 |
| evidence-capture | 8092 |
| llm-provider | 8090 |
| mcp-catalog | 8091 |
| Floci | 4566 |
| Redis | 6379 |
| PostgreSQL | 5432 |
| Ollama (호스트, 프로젝트 전용 포트) | 11435 |

Redis는 master·replica와 Sentinel 3(quorum 2)으로 구성한다.

컨테이너 포트는 전부 `127.0.0.1` 한정 바인딩.

MCP: `tool-runtime`의 `POST /mcp` 단일 엔드포인트. JSON-RPC 2.0 `initialize`·`tools/list`·`tools/call`·`prompts/list`·`prompts/get`·`resources/list`·`resources/read`·`resources/subscribe`·`resources/unsubscribe` 지원. 무상태이며 세션·SSE 미지원. 툴 실행은 기존 `/v1/tool-executions`와 같은 레지스트리·검증·timeout 경로. 설정된 외부 MCP 서버 툴은 `mcp-refresh-interval` 주기로 재발견. 서버별 연결 재사용, 세션 만료 시 목록 재초기화, 서버 병렬 발견 (ADR-0038). 계약 `contracts/http/tool-runtime.openapi.yaml` `/mcp`, 결정 ADR-0029.

## 2. 분산 구조 원칙

| 원칙 | 적용 |
| --- | --- |
| 서비스별 DB | chat, orchestrator, usage DB 분리. 다른 서비스 데이터는 API·이벤트로만 획득 |
| 계약 우선 | HTTP API는 `contracts/http/*.openapi.yaml`, 이벤트는 `contracts/events/*.schema.json`에 먼저 정의 후 구현. 하위 호환 단절 시 버전 상향 (`/v2`, `.v2.schema.json`) |
| 오케스트레이션 사가 | 다단계 흐름(에이전트 루프)은 `agent-orchestrator`의 상태 머신이 조율, 실패 시 보상(쿼터 해제) 실행 |
| 코레오그래피는 부수 효과 한정 | 사용량 기록처럼 요청 경로가 기다리지 않는 일은 이벤트(SQS)로 위임 |
| 모든 원격 호출에 명시적 timeout | 하위 호출 timeout < 상위 호출 timeout (timeout 예산, deadline 전파). 값은 SSM 설정 |
| 재시도는 멱등 호출 한정 | 횟수 제한 + 지수 백오프 + 지터. 생성 요청은 `Idempotency-Key`로 멱등 처리 |
| 멱등 소비자 | 이벤트는 `event_id` 기준 1회 처리 (DB unique 제약). SQS 중복 전달 전제 |
| 결과 미확인 상태 인정 | timeout·응답 유실은 실패가 아닌 `OUTCOME_UNKNOWN`. 대사(reconciliation)로 확정 |
| 하위 호출별 격벽(bulkhead) | 하위 서비스마다 HTTP 클라이언트 커넥션 풀 분리. 한 하위 서비스 지연이 다른 호출의 커넥션을 점유하지 않는 구조 |
| 컨텍스트 전파 | W3C `traceparent`를 모든 HTTP 호출과 SQS 메시지 속성으로 전파. `workspace_id`는 baggage로 전파 |
| DB 트랜잭션 안 원격 호출 금지 | 트랜잭션 범위는 상태 전이 저장까지, 원격 호출은 트랜잭션 밖. 의도적 위반은 장애 주입 메커니즘 한정 |

## 3. 핵심 흐름: 메시지 1건 = Agent Run 1건

```mermaid
sequenceDiagram
    autonumber
    participant C as chat-api
    participant O as agent-orchestrator
    participant U as usage-service
    participant G as llm-gateway
    participant P as llm-provider
    participant T as tool-runtime
    C->>C: 메시지 검증 후 저장 (사용자 ACCEPTED, 어시스턴트 IN_PROGRESS)
    C->>O: POST /v1/agent-runs (Run QUEUED)
    O->>U: POST /v1/quota-reservations
    alt 쿼터 부족
        U-->>O: 429 QUOTA_EXCEEDED
        O->>O: Run REJECTED
        O-->>C: 429 QUOTA_EXCEEDED
    else 예약 성공
        U-->>O: 예약 ID (Run QUOTA_RESERVED, IN_PROGRESS)
        loop 스텝 반복 (max_steps 이내)
            O->>G: POST /v1/model-invocations (MODEL_CALL)
            G->>P: POST /v1/chat/completions
            alt 응답 수신
                P-->>G: 응답 (툴 호출 요청 포함 가능)
                G-->>O: 응답
            else timeout 또는 응답 유실
                O->>O: Run OUTCOME_UNKNOWN (예약 유지, 재시도 없음)
            end
            opt 툴 호출 요청
                O->>T: POST /v1/tool-executions (TOOL_CALL)
                T-->>O: 툴 결과
            end
        end
        alt 최종 응답
            O->>O: Run COMPLETED 저장 후 확정 capture
        else max_steps 초과
            O->>O: Run INCOMPLETE 저장 후 확정 capture
        else 하위 오류
            O->>O: Run FAILED 저장 후 해제 release
        end
        O-->>C: Run 결과
    end
    C->>C: 어시스턴트 메시지 COMPLETED 또는 FAILED 저장
```

동기 경로 (사용자 대기)

| 순서 | 동작 | 결과·오류 |
| --- | --- | --- |
| 1 | `chat-api`의 메시지 검증·저장 | 사용자 메시지 `ACCEPTED`, 어시스턴트 메시지 `IN_PROGRESS`. 입력 오류 `400 INVALID_MESSAGE` |
| 2 | `chat-api` → `agent-orchestrator`: Agent Run 생성·실행 | Run `QUEUED` |
| 3 | 오케스트레이터 → `usage-service`: 예상 토큰만큼 쿼터 예약 | 부족 시 Run `REJECTED`, 엣지 `429 QUOTA_EXCEEDED` |
| 4 | 오케스트레이터 → `llm-gateway` → LLM 제공자: 모델 호출 | Step `MODEL_CALL` |
| 5 | 모델의 툴 호출 요청 시 오케스트레이터 → `tool-runtime`, 결과 첨부 후 4로 복귀 | Step `TOOL_CALL`. `max_steps` 초과 시 Run `INCOMPLETE` |
| 6 | 최종 응답 수신 시 쿼터 확정(`capture`) | Run `COMPLETED`. 실패 시 쿼터 해제(`release`, 보상) |
| 7 | `chat-api`의 어시스턴트 메시지 저장·응답 | 메시지 `COMPLETED` |

비동기 경로

| 순서 | 동작 | 비고 |
| --- | --- | --- |
| 8 | `llm-gateway`가 호출마다 `ModelUsageRecorded` 이벤트를 SQS에 발행 | Phase 0은 직접 발행. 발행 유실은 Phase 5에서 Outbox로 대응 |
| 9 | `usage-service`의 이벤트 소비, 예약에 실제 사용량 가산 | `event_id`로 중복 차단 |

**하위 장애의 엣지 증상 동일.** usage-service 지연과 LLM 제공자 지연 모두 chat-api 응답은 `504 UPSTREAM_TIMEOUT`.

## 4. 도메인 용어

| 소유 서비스 | 용어 | 뜻 | 코드 이름 |
| --- | --- | --- | --- |
| 공통 | 워크스페이스 | 쿼터·과금 단위인 고객 조직 | `WorkspaceId` |
| chat-api | 대화 | 사용자와 어시스턴트 간 메시지 묶음 | `Conversation`, `ConversationId` |
| chat-api | 메시지 | 대화 안의 메시지 하나. 역할 `USER`, `ASSISTANT` | `Message`, `MessageId`, `MessageRole` |
| orchestrator | 에이전트 정의 | 사용 모델, 허용 툴, 최대 스텝 수, 시스템 프롬프트 | `AgentDefinition`, `AgentId` |
| orchestrator | 에이전트 실행 | 메시지 하나에 응답하는 에이전트 실행 1회 | `AgentRun`, `AgentRunId` |
| orchestrator | 에이전트 스텝 | 실행 안의 단계 하나. 종류 `MODEL_CALL`, `TOOL_CALL` | `AgentStep`, `AgentStepKind` |
| llm-gateway | 모델 별칭 | 클라이언트 노출 모델 이름 (`aiops-chat-small`). 요청 필드 `model` | — |
| llm-gateway | 모델 배포 | 모델 별칭, 제공자 엔드포인트, 업스트림 모델의 묶음 | `ModelDeployment` |
| llm-gateway | 모델 호출 | 제공자 호출 시도 하나 | `ModelInvocation`, `ModelInvocationId` |
| tool-runtime | 툴 정의 | 이름, 입력 스키마, timeout | `ToolDefinition`, `ToolName` |
| tool-runtime | 툴 실행 | 툴 실행 시도 하나 | `ToolExecution` |
| usage-service | 토큰 쿼터 | 워크스페이스의 기간 내 토큰 한도와 사용량 | `TokenQuota` |
| usage-service | 쿼터 예약 | Agent Run 하나를 위해 확보한 토큰 | `QuotaReservation`, `ReservationId` |
| usage-service | 확정 | 예약 중 실제 사용량 확정 + 잔여 토큰 반환 (Stripe partial capture 대응) | `capture`, `CAPTURED` |
| usage-service | 해제 | 예약 전량 반환. 보상 흐름에서 쿼터를 되돌리는 동작 | `release`, `RELEASED` |
| 공통 | 보상 | 실패·취소 때 이미 수행한 쿼터 처리를 되돌리는 흐름. 쿼터 영역의 보상 = 해제 (`release`). 확정(`capture`)은 보상과 별개 동작 | 보상 흐름 (§5 AgentRun 규칙) |
| 공통 | 토큰 수 | 0 이상의 토큰 개수 | `TokenCount` |
| 이벤트 | 모델 사용량 기록 | 모델 호출 하나의 실제 토큰 사용량 | `ModelUsageRecorded` |

## 5. 상태 모델

규칙: `docs/guides/design-conventions.md` §4. 상태 값 출처: `docs/guides/naming-reference.md` §3.

### AgentRun (agent-orchestrator) — 오케스트레이션 사가 상태

```mermaid
stateDiagram-v2
    [*] --> QUEUED
    QUEUED --> REJECTED: 쿼터 부족 (정책 거절)
    QUEUED --> QUOTA_RESERVED
    QUEUED --> FAILED: usage 호출 실패
    QUOTA_RESERVED --> IN_PROGRESS
    QUOTA_RESERVED --> FAILED: 실행 시작 전 오류 → 보상(쿼터 해제)
    IN_PROGRESS --> IN_PROGRESS: 스텝 추가 (MODEL_CALL / TOOL_CALL)
    IN_PROGRESS --> COMPLETED: 최종 응답 + 확정
    IN_PROGRESS --> INCOMPLETE: max_steps 초과 또는 출력 한도(finish_reason LENGTH) → 실제 사용량 확정
    IN_PROGRESS --> FAILED: 하위 오류 → 보상(쿼터 해제)
    IN_PROGRESS --> OUTCOME_UNKNOWN: 모델 호출 timeout·응답 유실
    OUTCOME_UNKNOWN --> FAILED: 대사기 reconcile.after(2m) 경과 → OUTCOME_UNRESOLVED, 쿼터 해제
    QUEUED --> CANCELLED
    QUOTA_RESERVED --> CANCELLED: → 보상
    IN_PROGRESS --> CANCELLED: → 보상
    REJECTED --> [*]
    COMPLETED --> [*]
    INCOMPLETE --> [*]
    FAILED --> [*]
    CANCELLED --> [*]
```

| 항목 | 규칙 |
| --- | --- |
| `INCOMPLETE` | 한도 도달 종료. 시스템 장애와 구분. `incomplete_reason`: `MAX_STEPS_EXCEEDED`(스텝 한도), `OUTPUT_LIMIT_REACHED`(모델 `finish_reason=LENGTH`, 잘린 응답을 `output`에 기록). 보상은 해제(release) 대신 실제 사용량 확정(capture). 근거: OpenAI Responses `incomplete` + `incomplete_details.reason` |
| `FAILED` | 시스템 장애. `error`(`code`, `message`) 기록, DB·로그 키 `error_code` |
| `REJECTED` | 정책 거절. 시스템 장애와 구분. 하위 거절 코드(`QUOTA_EXCEEDED`, `WORKSPACE_NOT_FOUND`)를 `error`에 기록 |
| `OUTCOME_UNKNOWN` | 모델 호출 timeout·응답 유실. 쿼터 예약 유지(대사 대상), 재시도 미실행. 원인 코드를 `error`에 기록. 모델 호출 결과 조회 API 부재로 대사기(`AgentRunReconciler`)가 진입 후 2분 경과 Run을 `FAILED`(`OUTCOME_UNRESOLVED`)로 종료하고 예약 해제. 같은 키 재요청은 `504 OUTCOME_UNRESOLVED` (ADR-0008) |
| `max_steps` | MODEL_CALL + TOOL_CALL 합계. 새 스텝 시작 전 한도 도달 시 `INCOMPLETE` |
| 보상 순서 | 종료 상태 저장(조건부 갱신) 후 확정·해제 호출. 동시 취소와 경합 시 종료 전이 하나만 성공 (ADR-0008) |
| 보상 실패 | `compensation_pending=true` 플래그 대신 별도 상태 `COMPENSATION_FAILED` 추가로 확장 (boolean 플래그 금지, design-conventions §4). Phase 0 기준: 로그 기록, 예약은 usage-service 만료 처리 |

### AgentStep (agent-orchestrator)

```mermaid
stateDiagram-v2
    [*] --> IN_PROGRESS
    IN_PROGRESS --> COMPLETED
    IN_PROGRESS --> FAILED
    IN_PROGRESS --> TIMED_OUT
    COMPLETED --> [*]
    FAILED --> [*]
    TIMED_OUT --> [*]
```

재시도 시 기존 스텝 상태 불변, 새 스텝 생성.

### Message (chat-api)

```mermaid
stateDiagram-v2
    [*] --> ACCEPTED: 사용자 메시지
    ACCEPTED --> [*]
    [*] --> IN_PROGRESS: 어시스턴트 메시지
    IN_PROGRESS --> COMPLETED: Run 완료 저장
    IN_PROGRESS --> FAILED: 하위 오류
    IN_PROGRESS --> OUTCOME_UNKNOWN: 오케스트레이터 timeout 또는 504
    OUTCOME_UNKNOWN --> COMPLETED: Run 결과 대사 성공
    OUTCOME_UNKNOWN --> FAILED: Run 결과 대사 실패
    COMPLETED --> [*]
    FAILED --> [*]
```

`OUTCOME_UNKNOWN`: 오케스트레이터 응답 없음 또는 `504`. 응답은 `504` 유지, `run_id`를 대사 근거로 저장. 멱등 재응답은 저장한 원래 HTTP 상태(`error_http_status`: 502·503·504) 반환 (ADR-0009). `OUTCOME_UNKNOWN` 이후 전이를 수행하는 chat-api 대사 작업은 미구현.

### QuotaReservation (usage-service)

```mermaid
stateDiagram-v2
    [*] --> RESERVED
    RESERVED --> CAPTURED: 확정 (실제 사용량 확정, 잔여 토큰 반환)
    RESERVED --> RELEASED: 보상 (전량 반환)
    RESERVED --> EXPIRED: 만료 시각 경과 (만료 정리 작업 QuotaReservationExpirySweeper)
    CAPTURED --> [*]
    RELEASED --> [*]
    EXPIRED --> [*]
```

`ModelUsageRecorded` 반영 규칙 (ADR-0010):

| 예약 상태 | 이벤트 처리 |
| --- | --- |
| `RESERVED` | 예약의 이벤트 합계(`recorded_tokens`)에 입력 + 출력 토큰 가산. 쿼터 반영 0 (예약량이 쿼터 점유 중) |
| 확정 시점 | 쿼터 반영 사용량(`used_tokens`) = max(확정 요청 값, 이벤트 합계) |
| 해제·만료 시점 | 쿼터 반영 사용량 = 이벤트 합계 (이미 소비된 토큰). 만료는 해제와 같은 처리: 예약 토큰 반환 + 이벤트 합계 반영 |
| `CAPTURED`·`RELEASED`·`EXPIRED` 이후 도착 | 이벤트 합계 가산 후 쿼터 반영 사용량 증가분만 쿼터 사용량에 직접 가산 (확정 요청 값과의 이중 계산 방지) |
| 미등록 예약, 워크스페이스·Run 불일치, 계약 위반 | 미확인(ack 없음) → 5회 수신 후 DLQ |

중복 판정: `processed_event`(`event_id` unique) INSERT와 사용량 갱신의 단일 트랜잭션.

### ModelInvocation (llm-gateway), ToolExecution (tool-runtime)

```mermaid
stateDiagram-v2
    [*] --> IN_PROGRESS
    IN_PROGRESS --> COMPLETED
    IN_PROGRESS --> FAILED
    IN_PROGRESS --> TIMED_OUT
    COMPLETED --> [*]
    FAILED --> [*]
    TIMED_OUT --> [*]
```

`InvocationStatus` 공용 (`ModelInvocation`, `ToolExecution`). Phase 0은 저장 없이 span·로그로만 기록.

## 6. 기획서 대응

### 비즈니스 생명주기 (PROJECT.md §4.2)

| PROJECT.md §4.2 단계 | target | 서비스 | 발생 가능 문제 |
| --- | --- | --- | --- |
| 주문 요청 | 메시지 접수 | chat-api | 잘못된 입력(빈 메시지, 길이 초과, 없는 에이전트), 중복 전송 |
| 재고 확보 | 토큰 쿼터 예약 | usage-service | 같은 워크스페이스 동시 요청의 Lock 경합, 쿼터 소진 |
| 결제 요청 | LLM 제공자 호출 | llm-gateway | Timeout, 응답 유실 |
| 결제 확인 | 모델 응답 반영, 툴 실행 | orchestrator, tool-runtime | 중복 응답, 툴 실패, 상태 불일치 |
| 주문 확정 | Run 완료, 쿼터 확정 | orchestrator, usage-service | 트랜잭션 실패, 이벤트 중복 전달 |
| 주문 취소 | 진행 중 Run 취소 | orchestrator | 동시 취소, 상태 충돌 |
| 결제 취소 | 쿼터 예약 해제 | usage-service | 부분 실패 |
| 보상 처리 | 만료 예약 정리, 결과 미확인 Run 대사 | usage-service, orchestrator | 재시도 실패, 중복 보상 |

### 장애 시나리오 (PROJECT.md §4.3)

| ID | target 재현 방법 | 원인 위치 | 엣지(chat-api) 증상 |
| --- | --- | --- | --- |
| S01 | 빈 메시지, 길이 초과, 없는 에이전트 지정 | chat-api | `400 INVALID_MESSAGE` |
| S02 | 쿼터 소진 워크스페이스의 메시지 | usage-service | `429 QUOTA_EXCEEDED` |
| S03 | usage-service DB 커넥션 풀 고갈 | usage-service | `504 UPSTREAM_TIMEOUT` |
| S04 | 같은 워크스페이스 쿼터 행 동시 예약 (row lock 경합) | usage-service | 지연 증가, 일부 `504` |
| S05 | 인덱스 없는 사용량 집계 쿼리 | usage-service | 지연 증가 |
| S06 | LLM 제공자 응답 지연 | llm-provider | `504 UPSTREAM_TIMEOUT` |
| S07 | 제공자의 처리 후 응답 폐기 | llm-provider | `504`, Run `OUTCOME_UNKNOWN` |
| S08 | llm-gateway 요청 스레드 고갈 (느린 제공자 + 큰 timeout) | llm-gateway | 모든 에이전트 응답 지연, `504` 전파 |
| S09 | 특정 버전 llm-gateway의 토큰 계산 결함 | llm-gateway | 사용량 확정값 불일치 |
| S10 | SSM 파라미터 변경: usage-service DB 풀 최대 크기 축소(실행 중 반영) + 상시 커넥션 점유, 같은 시간대 다른 서비스 파라미터 무관 변경 | usage-service (설정) | `504 UPSTREAM_TIMEOUT` (S03과 같은 경로, 미측정) |
| S11 | S03 1건에서 엣지 지연·오류율·usage 풀·SQS 적체 알림 동시 발생 | usage-service | 알림 여러 건 |
| S12 | S03과 S06 동시 발생 | usage-service, 제공자 | `504` (원인 2개) |
| S13 | 한 서비스의 trace·로그 일부 유실 | 관측 | 근거 부족 |
| S14 | 해결된 장애의 같은 조건 재주입 | — | 이전과 같은 증상 |

- 에이전트 플랫폼 고유 장애 후보: 툴 실행 timeout, 에이전트 무한 루프(`max_steps` 초과 → `INCOMPLETE`), 스트리밍 응답 중단. 기획서 밖 항목이라 사용 전 ROADMAP 등재 필수
- Phase 0 재현 대상: S01, S03, S06. Phase 1 추가: S02 (`request.low-quota-workspace`). Phase 3 추가: S10 (`config.parameter` + `db.connection-hold`). chat-api timeout·`agent-run-timeout`은 기동 시 1회 조회(§9)라 실행 중 변경의 증상 유발 불가(나머지 4개 timeout은 5s 주기 반영) → 실행 중 반영되는 풀 크기를 원인 변경으로 사용, timeout 파라미터는 무관 변경 대상

## 7. 장애 주입 메커니즘

주입 구현 방식은 **메커니즘 이름** 기준. 장애 대상 시스템 코드에 시나리오 ID 금지 (AGENTS.md R4).

| 메커니즘 | 위치 | 방법 | 해제 |
| --- | --- | --- | --- |
| `provider.latency` | llm-provider | `PUT /admin/faults {"latency_ms", "ttl_seconds"}` | TTL 만료 또는 `DELETE /admin/faults` |
| `provider.error-rate` | llm-provider | `PUT /admin/faults {"error_rate", "ttl_seconds"}` | 동일 |
| `provider.response-drop` | llm-provider | `PUT /admin/faults {"drop_response_rate", "ttl_seconds"}`: 업스트림 처리 후 응답 폐기 | 동일 |
| `request.invalid-payload` | 부하 생성기 (`experiments/`) | 무효 입력(빈 내용, 공백, 길이 초과, 없는 에이전트) 비율 변경. target 상태 불변 | 주입 전 비율 복원, 실행기 종료 시 소멸 |
| `request.low-quota-workspace` | 부하 생성기 (`experiments/`) | 소량 한도 워크스페이스(`...0002`) 대화로 보내는 요청 비율 변경. 쿼터 예약 거절은 사용량 미변경, target 상태 불변 | 동일 |
| `db.connection-hold` | usage-service | `PUT /admin/faults/db-connection-hold {"connections", "ttl_seconds"}`: Hikari 풀 커넥션 N개를 트랜잭션 없이 점유, 나머지 요청은 커넥션 대기 (ADR-0012). 기본 비활성, Compose 로컬 환경만 활성 | TTL 만료, `DELETE /admin/faults/db-connection-hold`, 프로세스 종료 |
| `config.parameter` | SSM Parameter Store | 실험 실행기 SSM `PutParameter`(Overwrite), 원래 값·버전 정답 기록. 실행 중 반영 파라미터만 증상 유발(§9) | remove 단계에서 원래 값 `PutParameter`. 대상 쪽 TTL 없음 → 실행기 `finally` 복원 |
| `deploy.version` | Docker 이미지 태그 | 결함 버전 이미지로 교체 | 이전 태그로 교체 |

- SSM 변경 주입(`config.parameter`, 무관 변경)은 TTL 대신 복원 확인: 실행기 `finally` 복원·확인(실패 시 종료 코드 3) + `run_batch.sh` 실행마다 독립 확인(`experiments/tools/ssm_restore_check.py`, 실행 전 값 = 현재 값). SSM 값 자동 만료 미지원

## 8. 관측 기준

이름 규칙: `docs/guides/design-conventions.md` §7. 표준 이름 출처: OpenTelemetry GenAI semantic conventions v0.1.0 (`docs/guides/naming-reference.md` §2).

| 대상 | 기준 |
| --- | --- |
| 컨텍스트 전파 | 모든 서비스의 W3C trace context를 HTTP·SQS 메시지 속성으로 전파 |
| 오케스트레이터 span | Run: `invoke_agent {agent_name}`. 모델 호출 스텝: `chat {model}` (예: `chat aiops-chat-small`). 툴 호출 스텝: `execute_tool {tool_name}` |
| tool-runtime span | `execute_tool {tool_name}` (오케스트레이터와 같은 이름) |
| 하위 HTTP 호출 | 서비스 구분 가능한 HTTP client span(`POST /v1/quota-reservations` 등)과 `http.client.request.duration`, 속성 `server.service.name` (원인 위치 추적 근거). 쿼터 예약 전용 도메인 span 미생성 |
| SQS | span `send model-usage-events`, `process model-usage-events`. 지표 `messaging.client.sent.messages`, `messaging.process.duration` |
| GenAI 지표 | `gen_ai.invoke_agent.duration`, `gen_ai.client.inference.duration`, `gen_ai.client.inference.operation.input_tokens`·`output_tokens`, `gen_ai.execute_tool.duration` |
| usage-service DB 풀 | 문서·알림 이름 `db.client.connection.count{db.client.connection.state=used\|idle}`, `db.client.connection.pending_requests`, `db.client.connection.timeouts`. HikariCP 계측 이름(`hikaricp.connections.*`)은 대응표로 연결. 실행 중 풀 최대 크기: `hikaricp_connections_max{pool="usage-db"}` (SSM 변경 반영 확인 기준, §9) |
| 결과 미확인 Run | agent-orchestrator 게이지 `aiops.agent.runs.outcome_unknown` (Prometheus `aiops_agent_runs_outcome_unknown`): 현재 `OUTCOME_UNKNOWN` 상태 Run 수, DB 기준. 수집 시 조회, 캐시 최대 5s. 조회 실패 시 NaN. 태그: 공통 `application`만. 대사로 실패 확정된 누적 수는 카운터 `aiops.agent.runs.unresolved` |
| 로그 형식 | 전 서비스 JSON 한 줄. Java: Spring Boot `logstash` 형식(`@timestamp`, `@version`, `message`, `logger_name`, `thread_name`, `level`, `level_value`, `trace_id`, `trace_flags`, `span_id`, 사건 키, 예외 `stack_trace`). llm-provider: 같은 필드 이름(`structured_logging.py`, `python -m llm_provider`로 기동), uvicorn 시작·오류 로그 포함 |
| llm-provider 접근 로그 | 요청 1건당 1줄, 로거 `llm_provider.access`, `event=http_request_completed`, `http.request.method`, `url.path`, `http.response.status_code`, `duration_ms`, 서버 span의 `trace_id`·`span_id`. 수준: 5xx 외 INFO, 502·503 WARN `UPSTREAM_UNAVAILABLE`, 504 WARN `UPSTREAM_TIMEOUT`, 그 밖 5xx ERROR `INTERNAL_ERROR`. 오류 코드 기준은 HTTP 상태(응답 본문 `error.code` 미사용, 주입 흔적 방지). 응답 시작 전 취소는 상태 499(INFO). 제외: `/health`, `/health/upstream`, `/admin/*` (trace 계측 제외 대상과 동일) |

## 9. 실행 설정 (SSM Parameter Store)

경로 규칙 `/aiops/target/<service>/<kebab-key>`, 초기값·생성: `infra/README.md`. 조회 실패·부재·해석 불가 시 애플리케이션 속성 값 사용(기동 시) 또는 현재 값 유지(실행 중).

| 파라미터 | 사용 서비스 | 반영 시점 | 검증 |
| --- | --- | --- | --- |
| `/aiops/target/chat-api/agent-orchestrator-read-timeout` | chat-api | 기동 시 1회 (변경 반영에 재기동 필요, ADR-0006·0008) | 단위 있는 양수 시간 |
| `/aiops/target/agent-orchestrator/agent-run-timeout` | agent-orchestrator | 기동 시 1회 | 단위 있는 양수 시간 |
| `/aiops/target/agent-orchestrator/usage-service-read-timeout`, `llm-gateway-read-timeout`, `tool-runtime-read-timeout` | agent-orchestrator | 5s 주기 재조회, 실행 중 반영 | 단위 있는 양수 시간 |
| `/aiops/target/llm-gateway/llm-provider-read-timeout` | llm-gateway | 5s 주기 재조회, 실행 중 반영 | 단위 있는 양수 시간 |
| `/aiops/target/usage-service/db-max-pool-size` | usage-service | 실행 중: 5s 주기 조회(`aiops.target.parameter-store.refresh-interval`), 값이 바뀌면 Hikari 풀(`usage-db`)에 즉시 반영 | 정수 1~50 |
| `/aiops/target/usage-service/reservation-ttl` | usage-service | 기동 시 1회 (쿼터 예약 유효 시간, 애플리케이션 속성 기본 5m) | 단위 있는 양수 시간 |

usage-service DB 풀 크기 반영 규칙:

- 반영 경로: `HikariConfigMXBean.setMaximumPoolSize`·`setMinimumIdle`. `minimumIdle`: 기동 설정이 고정 크기 풀(미설정, HikariCP 기본)이면 새 최대 크기와 동일, 별도 값이면 `min(기동 값, 새 최대)`
- 확대: 새 커넥션은 요청 시 새 상한까지 생성. 축소: 유휴 커넥션 즉시 축출(`HikariPoolMXBean.softEvictConnections`), 사용 중 커넥션은 반환 시 종료. 축출 없으면 상한 초과 유휴 커넥션이 유휴 시간 만료(기본 10분)까지 대여 가능 → 축소 실효 0 (실측 r-20261128-ef77: 최대 6, 열린 커넥션 10)
- 반영 로그: INFO `event=db_max_pool_size_applied` (`previous_db_max_pool_size`, `db_max_pool_size`, `db_min_idle`). 무효 값: WARN `event=ssm_parameter_value_ignored`, `error_code=INVALID_PARAMETER_VALUE`, 현재 값 유지 (같은 무효 값 반복 시 경고 1회). 로그 전용 코드: HTTP 응답 계약(`contracts/http/common.yaml` ErrorCode) 대상 아님 → 분석 수집 분류 null
- 반영 확인 지표: `hikaricp_connections_max{pool="usage-db"}` (HikariCP 풀 통계 갱신 주기 1s). 변경 후 반영까지 대체로 조회 주기 5s + SSM 호출 상한 2s + 지표 갱신 1s 이내 (앱 스케줄러 `usage-scheduling-` 스레드 2개를 만료 예약 정리 작업과 공유, 장애 주입 만료 실행기와 분리)
- 기동 직후 첫 조회 전(최대 5s)은 애플리케이션 속성 값(기본 10) 적용
- 장애 주입 `db.connection-hold`의 점유 상한(`max_connections`)은 요청 시점의 현재 풀 최대 크기 기준

| Trace 조회 | Tempo `127.0.0.1:3200` (ADR-0045), Grafana Tempo datasource, `make trace-query`·`trace-search` |

| Loki | 3100 | 로그 집계·ruler 알림, Alloy 12345 내부 |

| postgres-exporter | 19187 | PostgreSQL 지표 |
| Redis Sentinel | 26379 내부 | master 감시·승격 |
| Alertmanager | 19093·19094·19095 | 알림 라우팅·억제, 3-node cluster |
| alert-sink | 18085 | Alertmanager webhook 수신 |
