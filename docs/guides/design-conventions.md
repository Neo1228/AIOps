# 설계 규칙: 구조, 명사, 상태, 동작

- 적용 범위: 저장소 전체 코드(장애 대상 시스템 target, 실험 도구, Incident Intelligence)
- 강제 구현 방식: 일부는 §10 기계적 검사, 나머지는 리뷰
- 이름 출처: 상태·오류·HTTP·관측 이름은 `docs/guides/naming-reference.md`(업계 용어 대조, §10 변경 권고 19건 채택)가 기준. 이 문서의 예시와 충돌 시 naming-reference 우선

## 1. 원칙

| # | 원칙 | 내용 |
| --- | --- | --- |
| 1 | 도메인 언어 명명 | 용어 출처는 `docs/architecture/target-system.md` §4(target), `docs/PROJECT.md` §5(Incident Intelligence). 업계 대응 용어는 `naming-reference.md`. 표에 없는 용어는 표에 먼저 추가 |
| 2 | 필요한 만큼만 추상화 | 인터페이스는 §3.3 조건 충족 시에만 |
| 3 | 명시적 상태 머신 | boolean 플래그 조합으로 상태 표현 금지 |
| 4 | 분산 환경 전제 | 모든 원격 호출의 실패·지연·결과 미확인 가능성 전제 |
| 5 | 관측 가능성 | 장애 분석이 프로젝트 목적. 이름, 오류 코드, 지표, 로그 키가 분석 근거 |

## 2. 구조

### 2.1 저장소

```text
contracts/
  http/<service>.openapi.yaml           서비스 HTTP API 계약 (구현보다 먼저 작성)
  events/<event-name>.v<N>.schema.json  이벤트 계약 (JSON Schema)
target-system/                          target (Gradle 멀티 프로젝트 루트)
  libs/shared-kernel/                  도메인 공용 값 객체·도메인 예외 (순수 Java, 도메인 패키지가 의존 가능한 유일한 공용 위치)
  libs/shared-web/                     서비스 공통 웹 기술 요소 (도메인 타입 금지)
  libs/shared-ssm/                     SSM 파라미터 조회·클라이언트 생성 (파라미터 이름은 서비스 소유)
  libs/shared-telemetry/               trace ID 조회, 메시지 W3C trace context 전파 (OpenTelemetry API만)
  libs/contract-test/                  contracts/ 계약과 구현의 일치 검사 지원 (테스트 전용)
  libs/arch-rules/                     ArchUnit 규칙 (모든 서비스 테스트 공유)
  services/<service>/                   Spring Boot 서비스 하나
  external/llm-provider/                외부 LLM 제공자 프록시 (Python, ADR-0003)
infra/                                  compose, Floci init 스크립트, DB init
experiments/  evaluation/  intelligence/  tools/
```

### 2.2 서비스 내부 패키지 (Java)

기능(하위 도메인) 단위 분할 후 그 안을 계층으로 분할 (package by feature, then by layer).

```text
aiops.<service>                   chat | orchestrator | llmgateway | usage | toolruntime
├── <Service>Application.java
├── <feature>/                          예: run, agent, quota, reservation, invocation, execution, conversation
│   ├── api/                            인바운드 어댑터: REST 컨트롤러, 요청·응답 DTO, 메시지 리스너
│   ├── application/                    유스케이스: 트랜잭션 경계, 호출 순서, 사가(saga)
│   ├── domain/                         엔티티, 값 객체, 상태 enum, 도메인 예외, 포트(인터페이스)
│   └── infrastructure/                 아웃바운드 어댑터: JDBC 저장소, HTTP 클라이언트, SQS, SSM
├── config/                             서비스 설정: 빈 구성, 설정 속성(`*Properties`), 관측 설정
├── web/                                웹 공통 어댑터: 오류 코드(`ErrorCode`), 오류 응답 매핑(`*ProblemExceptionHandler`)
├── observation/                        관측 장식(decorator): agent가 만들 수 없는 GenAI·메시지 span (§7)
└── fault/                              장애 주입 기능 (usage-service, 실험 전용 엔드포인트)
```

의존 방향:

```text
api ──▶ application ──▶ domain ◀── infrastructure
```

| 규칙 | 내용 |
| --- | --- |
| `domain` 순수성 | Spring, JDBC, AWS SDK, Jackson, 서블릿 API import 금지. 순수 Java |
| `api` 경계 | `infrastructure` 직접 사용 금지. 도메인 엔티티 대신 DTO로 응답 |
| 기능 간 참조 | `application`·`domain` 경유만 허용. 다른 기능의 `infrastructure` 참조 금지 |
| 순환 | 패키지 순환 의존 금지 |
| 금지 패키지 | `common`, `util`, `helper`, `misc`, `support`(복수형 포함). 서비스 설정은 `config`, 웹 공통 어댑터는 `web`, 서비스 간 공통 기술 요소는 `libs/shared-*` |
| 4계층 검사 범위 | `api`·`application`·`domain`·`infrastructure` 의존 방향 검사는 기능 패키지만 대상. `config`·`web`·`observation`·`fault`는 계층 밖 구성 요소로 검사 제외(금지 패키지·순환 검사는 적용) |
| 기술 라이브러리(`libs/shared-web`·`shared-ssm`·`shared-telemetry`) | 오류 응답 형식, 오류 분류, 표준 헤더 이름, 요청 컨텍스트, SSM·관측 공용 코드 같은 **기술 요소만**. 도메인 타입(`AgentRun`, `TokenCount`) 금지. 서비스 간 도메인 모델 공유는 분산 모놀리스 |
| `libs/shared-kernel` | 특정 서비스 업무에 속하지 않는 범용 값 객체·도메인 예외만 허용(`IdempotencyKey`, `IllegalStatusTransitionException`). 서비스 업무 엔티티·상태 enum 금지 |

### 2.3 Python 패키지

- `src/<package>/` 레이아웃, `uv` 관리
- 모듈 4개 이상이면 Java와 같은 계층(`domain/`, `application/`, `adapters/`)으로 분할. llm-provider 같은 소형 서비스는 평평한 구조(`app.py`, `faults.py`) 허용
- 의존 방향은 Java와 동일: `adapters → application → domain`

## 3. 명사: 구체화와 추상화

### 3.1 구체 타입 대상

| 대상 | 규칙 | 예 |
| --- | --- | --- |
| 식별자 | 원시 타입(`String`, `UUID`) 대신 값 객체 | `AgentRunId`, `WorkspaceId`, `ReservationId` |
| 수량·단위 | 값 객체에서 범위 검증 | `TokenCount` (0 이상) |
| 시간 | `Instant`(시각), `Duration`(길이). `long millis` 금지 | `Duration providerReadTimeout` |
| 선택지 | boolean 매개변수 대신 enum | `MessageRole.USER` (not `isUser`) |
| 불변식 있는 컬렉션 | 일급 컬렉션 | `AgentSteps`(max_steps 검사) |
| 같은 타입, 다른 의미 | 필드 이름으로 구분, 타입 추가 금지 | `estimatedTokens`, `consumedTokens` |

Java 값 객체는 `record` + compact constructor 검증. Python은 `@dataclass(frozen=True)`.

### 3.2 금지 이름

- 책임이 드러나지 않는 이름 금지: `Manager`, `Helper`, `Util`, `Utils`, `Processor`, `Data`, `Info`, `Item`, `Object`, `Common`, `Base`, `Impl`, `Wrapper`
- `Handler`는 프레임워크 콜백(예: `@ExceptionHandler` 모음 클래스) 한정
- 외부 의존 대체 구현 이름에 `Mock`·`Fake` 금지, 구현 방식 이름 사용 (naming-reference §9)

### 3.3 추상화(인터페이스) 조건

아래 조건 **하나 이상** 충족 시에만 인터페이스 작성.

| 조건 | 이유 | 예 |
| --- | --- | --- |
| (a) 프로세스 경계 밖 의존: DB, HTTP, SQS, SSM, 시계, 난수 | 테스트 대역(test double)·장애 주입 지점 필요 | `AgentRunRepository`, `QuotaClient`, `UsageEventPublisher`, `java.time.Clock` |
| (b) 현재 구현 2개 이상 | 실제로 갈라지는 동작 존재 | `Tool` (계산기, 검색 …) |
| (c) 실험으로 교체·비교할 전략 | 비교 실험 자체가 요구사항 | Incident Intelligence의 `IncidentMatcher`(A1~A8), `ChangeRanker` |

그 밖에는 구체 클래스. 금지 사례:

- 구현 1개, 경계도 아닌 대상의 "깔끔해 보이는" 인터페이스
- 코드 재사용 목적의 추상 기반 클래스(`AbstractService`, `BaseEntity`)
- 범용 프레임워크 자체 제작 (`Repository<T, ID>`, 범용 `StateMachine<S, E>` 엔진)

이름: 인터페이스 = **역할**, 구현 = **구현 방식·전략 + 역할**. `I` 접두사·`Impl` 접미사 금지.

| 인터페이스 | 구현 |
| --- | --- |
| `QuotaClient` | `HttpQuotaClient` |
| `AgentRunRepository` | `JdbcAgentRunRepository` |
| `ModelProvider` | `OpenAiCompatibleModelProvider` |
| `IncidentMatcher` | `ExactMessageIncidentMatcher` |

### 3.4 계층별 이름

| 계층 | 형태 | 예 |
| --- | --- | --- |
| domain | 개념 이름 그대로 | `AgentRun` |
| api (HTTP) | `<동사><명사>Request`, `<명사>Response` | `CreateAgentRunRequest`, `AgentRunResponse` |
| infrastructure (DB 매핑) | `<명사>Row` | `AgentRunRow` |
| 이벤트 | 과거형 사건 이름 (§5.3) | `ModelUsageRecorded` |

### 3.5 추상화 수준 분리

- target: `Message`(사용자 대상 메시지) ≠ `AgentRun`(그 메시지의 응답 실행) ≠ `AgentStep`(실행 안의 단계) ≠ `ModelInvocation`(제공자 호출 시도) ≠ `ToolExecution`(툴 실행 시도)
- Incident Intelligence: `Event` ≠ `Alert` ≠ `Incident`, `Incident`(업무) ≠ `Investigation`(분석 실행), `Hypothesis` ≠ `RootCause`. `Evidence`에 출처와 수집 시각 필수
- 상위 개념의 하위 개념 포함은 허용, 한 클래스의 두 수준 겸임 금지

## 4. 상태

상태 값 출처: naming-reference §3 (OpenAI Run·Response 어휘 우선).

| # | 규칙 | 내용 |
| --- | --- | --- |
| 1 | 단일 상태 필드 | 상태 있는 엔티티는 `status` 필드 하나 + `<Entity>Status` enum |
| 2 | 상태 이름 형태 | 형용사·과거분사·진행형: `QUEUED`, `IN_PROGRESS`, `QUOTA_RESERVED`, `COMPLETED`, `INCOMPLETE`. 동사 원형(`QUEUE`, `RUN`) 금지 |
| 3 | boolean 상태 플래그 금지 | `isCompleted`, `isFailed`, `compensationPending` 금지. 플래그 조합은 불가능한 상태 유발 → 상태 추가 |
| 4 | 전이 표 단일화 | enum이 허용 다음 상태 보유 (`Set<Status> allowedNext()`). 표 밖 전이는 `IllegalStatusTransitionException(entity, id, from, to)` |
| 5 | 도메인 메서드 전이 | 메서드 이름은 발생 사건 동사: `run.reserveQuota(reservationId, now)`, `run.complete(now)`, `run.fail(ErrorCode.UPSTREAM_TIMEOUT, now)`, `run.markIncomplete(IncompleteReason.MAX_STEPS_EXCEEDED, now)`, `run.cancel(now)`. `setStatus()` 금지 |
| 6 | 종료 상태 명시 | 종료 상태에서 나가는 전이 0개 |
| 7 | 실패 이유는 코드 필드 | `status=FAILED` + `error`(`code`, `message`), DB 컬럼·로그 키 `error_code`. 한도 도달은 `status=INCOMPLETE` + `incomplete_reason`. 정책 거절은 별도 상태 `REJECTED` |
| 8 | 결과 미확인 기록 | timeout·응답 유실 뒤 `OUTCOME_UNKNOWN`, 대사로 확정 |
| 9 | 업무 상태와 실행 상태 분리 | `Message`와 `AgentRun`, `Incident`와 `Investigation`의 상태 각각 보유 (PROJECT.md §5.1) |
| 10 | 시간 경과 상태 | `EXPIRED`는 명시적 정리 작업(sweeper)이 변경. 조회 시점 계산 금지 |

저장 규칙:

| 대상 | 규칙 |
| --- | --- |
| `status` 컬럼 | `text` + `CHECK` 제약으로 허용 값 강제 |
| 전이 | 조건부 갱신으로 원자 처리: `UPDATE ... SET status = :to, version = version + 1 WHERE id = :id AND status = :from`. 갱신 행 0이면 동시성 충돌 |
| 전이 이력 | `<entity>_status_history`(from, to, reason, occurred_at, trace_id). 장애 분석 근거 |

- 테스트: 전이 표 전체의 매개변수화 테스트 (허용 전이 성공, 나머지 전부 실패)
- 문서: 새 상태 머신은 `docs/architecture/target-system.md` §5에 `stateDiagram`으로 기재

## 5. 동작

### 5.1 명령과 조회

| 종류 | 이름 | 규칙 |
| --- | --- | --- |
| 명령 (상태 변경) | 동사 + 목적어 | `createAgentRun`, `reserveQuota`, `captureReservation`, `releaseReservation`, `invokeModel`, `executeTool` |
| 조회: 부재 가능 | `find*` | `Optional`(Java), `None`(Python) 반환 |
| 조회: 존재 보장 | `get*` | 부재 시 `<Noun>NotFoundException` |
| 조회: 복수 | `list*`, `search*` | 페이지 단위 반환 (AIP-158 `page_size`, `page_token`, `next_page_token`) |
| 확인 | `exists*`, `count*`, `can*` | 상태 불변 |

- 조회의 상태 변경 금지. 명령은 반환값 없음 또는 생성 리소스 ID만 반환
- application 계층 클래스: `<Aggregate>Service`(예: `QuotaReservationService`). 여러 서비스 순차 호출 + 보상 흐름: `<Process>Saga`(예: `AgentRunSaga`)

### 5.2 HTTP API

| 항목 | 규칙 |
| --- | --- |
| 경로 | `/v1/<복수 명사, kebab-case>` (`/v1/agent-runs`, `/v1/quota-reservations`, `/v1/tool-executions`) |
| 생성 | `POST` → `201 Created` + `Location`. operationId `create<Resource>` |
| 멱등성 | 클라이언트의 `Idempotency-Key` 전송. 같은 키·같은 본문 → 같은 결과, 같은 키·다른 본문 → `422 IDEMPOTENCY_KEY_REUSED`, 첫 요청 처리 중 → `409 IDEMPOTENCY_REQUEST_IN_PROGRESS` (IETF draft-09) |
| CRUD 밖 상태 전이 | 하위 리소스 `POST` (`POST /v1/quota-reservations/{id}/capture`, `/release`) |
| 표기 | JSON 필드 `snake_case`, 시각 ISO-8601 UTC, 식별자 UUID 문자열, enum 값 `UPPER_SNAKE_CASE`(AIP-126) |
| 순서 | 계약(`contracts/http/*.openapi.yaml`) 선수정 후 구현 |

### 5.3 이벤트

| 항목 | 규칙 |
| --- | --- |
| 이름 | **과거형 사건** `<명사><과거분사>`: `ModelUsageRecorded`, `AgentRunCompleted` |
| 비동기 명령 | 명령형 이름 (`CaptureReservation`). 이벤트와 혼용 금지 |
| 공통 필드 | `event_id`(UUID), `event_type`, `schema_version`, `occurred_at`, `producer`, 메시지 속성 `traceparent` |
| 소비 | `event_id` 기준 멱등 처리 (DB unique 제약). 순서 보장 가정 금지 |
| 스키마 | `contracts/events/<event-name>.v<N>.schema.json`. 필드 추가는 하위 호환, 삭제·의미 변경은 새 버전 |

### 5.4 오류

전 서비스 공통 형식: RFC 9457 Problem Details(`application/problem+json`) + 확장 멤버 (`libs/shared-web`, `contracts/http/common.yaml` `Problem`).

```http
HTTP/1.1 429 Too Many Requests
Content-Type: application/problem+json
X-Request-Id: 7f0c3a52-2f0b-4a8e-9d43-0d6f3b0c1a11
```

```json
{
  "type": "about:blank",
  "title": "Too Many Requests",
  "status": 429,
  "detail": "workspace quota exceeded",
  "instance": "/v1/conversations/3c1e.../messages",
  "code": "QUOTA_EXCEEDED",
  "category": "POLICY_REJECTION",
  "request_id": "7f0c3a52-2f0b-4a8e-9d43-0d6f3b0c1a11",
  "trace_id": "4bf92f3577b34da6a3ce929d0e0e4736"
}
```

| 멤버 | 규칙 | 근거 |
| --- | --- | --- |
| `type` | Phase 0은 `about:blank`. 코드별 문서 URI 도입 시 절대 URI | RFC 9457 §3.1.1, §4.2.1 |
| `title` | `about:blank`이면 HTTP 상태 문구 (`Too Many Requests`, `Gateway Timeout`). 종류 구분은 `code` | RFC 9457 §4.2.1 |
| `status` | HTTP 상태 코드와 동일 | RFC 9457 §3.1.2 |
| `detail` | **증상**만 기재. 원인 추측 금지 ("database pool exhausted" 금지, "upstream request timed out" 허용) | — |
| `instance` | 관련 리소스 URI | RFC 9457 §3.1.5 |
| `code` | `[A-Z][A-Z0-9_]+[A-Z0-9]`, 63자 이하. 한 번 정한 코드 변경 금지, 추가만 허용 | AIP-193 |
| `category`, `request_id`, `trace_id` | 확장 멤버 | RFC 9457 §3.2 |

| category | 뜻 | HTTP | 코드 예 |
| --- | --- | --- | --- |
| `POLICY_REJECTION` | 정상 정책 거절. 시스템 장애와 구분 | 400, 404, 409, 422, 429 | `INVALID_MESSAGE`, `AGENT_NOT_FOUND`, `MODEL_NOT_FOUND`, `IDEMPOTENCY_KEY_REUSED`, `QUOTA_EXCEEDED` |
| `SYSTEM_FAILURE` | 시스템 장애 | 500, 502, 503, 504 | `UPSTREAM_TIMEOUT`, `UPSTREAM_UNAVAILABLE`, `INTERNAL_ERROR` |

- 하위 서비스 정책 거절(`QUOTA_EXCEEDED`)은 그대로 전달
- 하위 서비스 시스템 장애는 호출 측에서 `UPSTREAM_TIMEOUT` / `UPSTREAM_UNAVAILABLE`로 변환. 하위 서비스 식별은 응답 대신 span·로그(`server.service.name`)에 기록
- 리소스에 남는 최종 오류: `error`(`code`, `message`) 객체 (`common.yaml` `ErrorDetail`). `failure_reason`·`failure_code` 같은 별도 필드 금지

## 6. 서비스 간 통신

| 규칙 | 내용 |
| --- | --- |
| timeout 명시 | 모든 HTTP 클라이언트에 connect/read timeout 설정. 기본값 의존 금지 |
| timeout 예산 | 하위 timeout 합 < 상위 timeout (deadline 전파). Run 안 예약·모델·툴 호출은 남은 deadline(`remaining()`)으로 제한, 정산 호출(capture·release)은 deadline 밖 고정 timeout(usage-service read 2s) 적용. 최악 Run 시간 = Run timeout + 정산 timeout (90s + 2s = 92s) < chat-api read timeout(100s). 값은 SSM 파라미터(`/aiops/target/<service>/<key>`) |
| 재시도 | 멱등 호출만. 최대 2회, 지수 백오프 + 지터. 모델 호출은 재시도 금지 (중복 과금 방지) |
| 격벽(bulkhead) | 하위 서비스마다 HTTP 클라이언트 커넥션 풀 분리 |
| 표준 헤더 | `traceparent`, `baggage`(workspace_id), `Idempotency-Key`, `X-Request-Id` |
| 트랜잭션 | DB 트랜잭션 안 원격 호출 금지 |

Phase 0 timeout 초기값 (측정 전 가정, SSM 파라미터로 변경):

| 호출 | read timeout | SSM 키 |
| --- | --- | --- |
| chat-api → agent-orchestrator | 100s | `/aiops/target/chat-api/agent-orchestrator-read-timeout` |
| agent-orchestrator: Agent Run 전체 | 90s | `/aiops/target/agent-orchestrator/agent-run-timeout` |
| agent-orchestrator → usage-service | 2s | `/aiops/target/agent-orchestrator/usage-service-read-timeout` |
| agent-orchestrator → llm-gateway | 12s | `/aiops/target/agent-orchestrator/llm-gateway-read-timeout` |
| agent-orchestrator → tool-runtime | 70s | `/aiops/target/agent-orchestrator/tool-runtime-read-timeout` |
| llm-gateway → LLM 제공자 | 10s | `/aiops/target/llm-gateway/llm-provider-read-timeout` |
| llm-provider → Ollama (모의 제공자 업스트림) | 9s | 환경 변수 `LLM_PROVIDER_UPSTREAM_TIMEOUT_SECONDS` (SSM 미사용, 호출 측 10s 아래로 유지해 게이트웨이 포기 뒤 업스트림 호출 지속 방지) |
| llm-provider 응답 유실 주입 무응답 유지 | 120s | 환경 변수 `LLM_PROVIDER_DROP_HOLD_SECONDS` (장애 주입 전용, 호출 측 timeout 발생 보장 목적으로 의도적 초과) |
| usage-service DB 커넥션 획득 대기 (HikariCP `connectionTimeout`) | 30s | 애플리케이션 속성 `spring.datasource.hikari.connection-timeout` (SSM 미사용). HikariCP 기본값 명시 (실험용 조정 대상 외). 하위 timeout < 상위 원칙의 예외: 라이브러리 기본값 유지. 영향: 풀 고갈 시 호출 측 usage-service read timeout(2s)이 먼저 발생, 대기 요청은 최대 30s Tomcat 스레드 점유 (ADR-0012) |

## 7. 관측 이름

- 우선순위: OpenTelemetry semantic conventions(GenAI v0.1.0, HTTP·DB·messaging) → 도메인 이름 `aiops.` 접두사
- 이름별 출처 URL: naming-reference §2

### 7.1 span

| 대상 | 이름 | kind |
| --- | --- | --- |
| Agent Run | `invoke_agent {agent_name}` | INTERNAL |
| 모델 호출 스텝 | `chat {model}` (예: `chat aiops-chat-small`) | CLIENT |
| 툴 실행 (orchestrator·tool-runtime 공통) | `execute_tool {tool_name}` | INTERNAL |
| 서비스 간 HTTP | `{method} {route}` (예: `POST /v1/quota-reservations`). 쿼터 예약 전용 도메인 span 미생성 | CLIENT / SERVER |
| SQS 발행·소비 | `send model-usage-events`, `process model-usage-events` | PRODUCER / CONSUMER |

### 7.2 속성·지표 태그

| 속성 | 용도 |
| --- | --- |
| `gen_ai.operation.name` | 스텝 종류: `chat`, `execute_tool`, `invoke_agent` |
| `gen_ai.request.model`, `gen_ai.response.model` | 요청 모델 별칭(`aiops-chat-small`), 실제 업스트림 모델(`qwen2.5:1.5b`) |
| `gen_ai.provider.name` | `ollama` |
| `gen_ai.agent.name` | `invoke_agent` span의 `AgentDefinition` 이름 |
| `gen_ai.tool.name`, `gen_ai.tool.call.id` | 툴 이름, 제공자 툴 호출 ID |
| `gen_ai.conversation.id` | 대화 식별자 (span 속성 한정) |
| `error.type` | 실패 구분. 값은 오류 코드(`UPSTREAM_TIMEOUT`), 성공 시 미기록 |
| `server.service.name` | 클라이언트 측 하위 서비스 이름 |
| `service.name` | 리소스 속성 (지표 태그 금지) |
| `aiops.agent_run.id` | 도메인 속성 (span 한정, 지표 태그 금지) |

| 구분 | 태그 |
| --- | --- |
| 허용 지표 태그 (저카디널리티) | `gen_ai.operation.name`, `gen_ai.request.model`, `gen_ai.response.model`, `gen_ai.provider.name`, `gen_ai.tool.name`, `error.type`, `server.service.name`, `messaging.system.name`, `messaging.operation.name`, `messaging.destination.name` |
| 금지 지표 태그 (고카디널리티·정답 누설) | `workspace_id`, `conversation_id`, `aiops.agent_run.id`, 메시지 내용, 시나리오 ID |

### 7.3 지표

| 대상 | 이름 | 종류·단위 |
| --- | --- | --- |
| Agent Run 지연·건수·실패 | `gen_ai.invoke_agent.duration` (건수 = count, 실패 = `error.type`) | histogram, `s` |
| 실행당 스텝 수 | `gen_ai.invoke_agent.inference_calls`, `gen_ai.invoke_agent.tool_calls` | histogram |
| 모델 호출 지연 | `gen_ai.client.inference.duration` | histogram, `s` |
| 호출별 토큰 | `gen_ai.client.inference.operation.input_tokens`, `gen_ai.client.inference.operation.output_tokens` | histogram, `{token}` |
| 툴 실행 지연 | `gen_ai.execute_tool.duration` | histogram, `s` |
| 하위 HTTP 호출 | `http.client.request.duration`, `http.server.request.duration` | histogram, `s` |
| DB 커넥션 풀 | `db.client.connection.count{db.client.connection.state=used\|idle}`, `db.client.connection.pending_requests`, `db.client.connection.timeouts`, `db.client.connection.wait_time`. HikariCP 계측 이름(`hikaricp.connections.*`)은 대응표로 연결 | gauge·counter·histogram |
| SQS | `messaging.client.sent.messages`, `messaging.client.consumed.messages`, `messaging.process.duration`, `messaging.system.name=aws.sqs` | counter·histogram |
| 표준 부재 도메인 지표 | Micrometer 점 표기 `aiops.<영역>.<명사>` (예: `aiops.quota.reservations`). 이름에 `total` 금지, Prometheus 변환 시 `_total`·`_seconds` 부여 | counter 등 |

### 7.4 로그

| 대상 | 규칙 | 예 |
| --- | --- | --- |
| 형식 | JSON 한 줄, 키 `snake_case` | — |
| `event` 키 | 발생 사건의 과거형 snake_case | `agent_run_completed`, `quota_reservation_rejected`, `quota_reservation_captured` |
| 공통 키 | 해당 시 기록 | `run_id`, `workspace_id`, `conversation_id`, `error_code`, `server.service.name`, `duration_ms`, `trace_id`, `span_id` |
| 개인정보 | 프롬프트·응답 본문 기록 금지. 길이·토큰 수만 기록 | `input_chars`, `input_tokens`, `output_tokens` |

로그의 `run_id`, `workspace_id`는 허용 (로그는 카디널리티 제약 부재). 지표 태그에는 금지.

## 8. 테스트

| 언어 | 클래스·파일 | 메서드 | 예 |
| --- | --- | --- | --- |
| Java | `<대상>Tests` | 행동 서술 camelCase | `rejectsRunWhenQuotaIsExhausted` |
| Python | `test_<대상>.py` | `test_<행동>_when_<조건>` | `test_fault_expires_when_ttl_passes` |

| 계층 | 범위 | 도구 |
| --- | --- | --- |
| domain | 상태 전이, 값 객체 검증 | JUnit 단독 (Spring 미사용) |
| application | 유스케이스, 사가 보상 | 포트를 테스트 대역(`InMemory*`, `Fixed*`, `Recording*`, naming-reference §9)으로 교체 |
| api | 요청 검증, 오류 매핑 | Spring MVC slice 테스트 |
| 구조 | 패키지 의존, 금지 이름 | ArchUnit (`libs/arch-rules`) |
| 계약 | 상태·역할 enum, 오류 코드와 `contracts/` 정의 일치 | 서비스별 `ContractConformanceTests` + `libs/contract-test`(`ContractSchemas`, `ContractEnumAssertions`). `make test-java` 포함 |

## 9. Incident Intelligence (`intelligence/`, 운영 자동화 시스템)

`intelligence/`의 Python 패키지 `incident_intelligence`: 기획서 생명주기 단계 = 기능 패키지.

```text
incident_intelligence/
  ingestion/      Event·Alert 수집과 정규화
  correlation/    지문, 중복 제거, Incident 후보 그룹화, 반복 판정(Judgment)과 내보내기
  retrieval/      과거 장애 검색 전략 구현 (IncidentMatcher 구현체 한정)
  alert_processing/ 알림 큐(멱등 수신·그룹 작업·lease Worker·DLQ·Backpressure), E1 동기 처리
  investigation/  Investigation 실행, Planner, Tool Executor
  evidence/       Evidence 수집·검증, Hypothesis 관리
  change/         Change Event 수집, ChangeRanker 전략
  review/         담당자 검토
  knowledge/      검증된 지식과 조사 전략
  persistence/    DB 연결, 스키마 마이그레이션 실행기와 SQL 파일 (기능 패키지 아님)
```

- 기능 패키지 내부: `domain/`, `application/`, `adapters/`
- 포트(Protocol)는 `<기능>/application/ports.py` 한 곳. 유스케이스 모듈에 포트 정의 금지
- 기능 간 의존은 단방향(`ingestion ← evidence ← correlation ← retrieval`, `ingestion ← correlation`, `correlation ← review`), 순환 금지 (Java `NO_CYCLES_BETWEEN_FEATURES`와 동일 기준)
- 포트 소유는 소비 측 기능. 예: `IncidentMatcher`는 `correlation/application/ports.py`, 구현은 `retrieval/adapters/` (retrieval이 correlation 도메인 `Incident` 사용, 반대 방향 포트 배치 시 순환)
- 다른 기능 참조는 `application/ports.py`와 `domain/`만. 다른 기능의 `adapters/`·유스케이스 모듈 import 금지 (구성 루트 `cli.py` 예외)
- 금지 패키지 이름: `support`, `common`, `commons`, `util`, `utils`, `helper`, `helpers`, `misc` (`make lint-guardrails`)
- 비교 실험 대상(검색 A1~A8, 변경 순위, Agent 구조)은 §3.3(c)에 따른 전략 인터페이스
- LLM 호출 코드는 `adapters/` 한정. 정규화, 중복 제거, 권한 검증, 근거 ID 검증은 LLM 미사용 (AGENTS.md R5)
- `evaluation/` 참조 금지 (AGENTS.md R4)

## 10. 기계적 검사

| 규칙 | 검사 |
| --- | --- |
| 계층 의존 방향, domain의 프레임워크 import 금지, 기능 간 infrastructure 참조 금지, 패키지 순환 | ArchUnit (`target-system/libs/arch-rules`) |
| 금지 이름 (§3.2), `Impl` 접미사, `I` 접두사 인터페이스 | ArchUnit (Java), `make lint-guardrails` (Python) |
| 게이트 기술, 허용 AWS 서비스, 정답 격리, 시나리오 누출, ADR 필수 절 | `make lint-guardrails` |
| 계약 형식 | `make lint-openapi` |
