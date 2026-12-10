# 명명 참고: 업계 용어 대조와 변경 권고

> 조사일 2026-11-27. 대조 대상: `docs/architecture/target-system.md` §4–§5, `docs/guides/design-conventions.md` §5–§7, `contracts/http/*.openapi.yaml`, `contracts/events/*.schema.json`.
> 외부 LLM 제공자 대체 구현 이름은 `llm-provider`(경로 `target-system/external/llm-provider/`, 호스트 Ollama 전달 프록시, ADR-0003) 기준.
> 표의 "권고" 열: 유지, 변경(→ 새 이름), 채택(새로 도입), 미채택.
> 적용 상태: §10 변경 권고 19건 전부 채택. "우리 현재 이름" 열은 변경 전 이름 기록(대조 근거). 반영 위치: `contracts/`, `target-system/`, `docs/architecture/target-system.md`, `docs/guides/design-conventions.md`.

## 1. 결정 원칙

| 순위 | 출처 종류 | 이 문서에서 쓴 출처 |
| --- | --- | --- |
| 1 | 표준·스펙 | IETF RFC·Internet-Draft, W3C, OpenTelemetry semantic conventions, OpenAPI, MCP, A2A, gRPC |
| 2 | 대표 벤더 API·가이드 | OpenAI, Anthropic, Stripe, AWS, Google AIP, Microsoft Azure, Zalando API 가이드 |
| 3 | 널리 쓰이는 오픈소스 | LiteLLM, LangGraph·LangChain, OpenAI Agents SDK, Envoy, Ollama, Spring Boot, Micrometer, Prometheus |

| 규칙 | 내용 |
| --- | --- |
| 상위 순위 우선 | 순위가 다른 출처끼리 충돌하면 상위 순위 용어 |
| 같은 순위 충돌 | 이미 채택한 출처 계열 유지 (예: 페이지 규약 AIP-158, 오류 코드 형식 AIP-193) |
| 업계 용어 부재 | 도메인 용어 유지 + 근거 열에 "업계 용어 부재" 표시 |
| 개발 단계 스펙 | 버전 고정 (OTel GenAI v0.1.0, 상태 Development). 개정 시 이 문서 갱신 |
| 변경 비용 | 비용이 이득보다 크면 유지, 근거 열에 사유 |
| 외부 의존 대체 구현 | `mock`·`fake` 단어 금지, 구현 방식 이름 사용 (§9) |

## 2. OpenTelemetry 관측 이름

버전: GenAI semconv는 2026-11-21 별도 저장소 `semantic-conventions-genai` v0.1.0으로 이전 ([릴리스](https://github.com/open-telemetry/semantic-conventions-genai/releases/tag/v0.1.0), semconv v1.45.0 의존). v0.1.0에서 `gen_ai.client.token.usage`·`gen_ai.token.type` 폐기, 추론·툴·에이전트 호출의 `gen_ai.client.operation.duration` 기록 중단.

### 2.1 span 이름

| 우리 현재 이름 | 업계 용어 | 출처(URL) | 권고 | 근거 |
| --- | --- | --- | --- | --- |
| `agent_run` | `invoke_agent {gen_ai.agent.name}`, span 유형 `gen_ai.invoke_agent.internal` | <https://github.com/open-telemetry/semantic-conventions-genai/blob/main/docs/gen-ai/gen-ai-agent-spans.md> | 변경 → `invoke_agent {agent_name}` | LLM이 툴 호출로 흐름을 정하는 프로세스 내부 에이전트 실행의 표준 operation |
| `agent_step model_call` | `chat {gen_ai.request.model}`, span 유형 `gen_ai.client.inference`, kind CLIENT | <https://github.com/open-telemetry/semantic-conventions-genai/blob/main/docs/gen-ai/client-inference.md> | 변경 → `chat aiops-chat-small` 형태 | 채팅형 추론 호출의 표준 operation `chat` |
| `agent_step tool_call`, `tool execute` | `execute_tool {gen_ai.tool.name}`, kind INTERNAL | <https://github.com/open-telemetry/semantic-conventions-genai/blob/main/docs/gen-ai/execute-tool.md> | 변경 → `execute_tool {tool_name}` (orchestrator·tool-runtime 공통) | 툴 실행 표준 span 이름 |
| `quota reserve` | HTTP span `{method} {target}` → `POST /v1/quota-reservations` | <https://opentelemetry.io/docs/specs/semconv/http/http-spans/> | 변경 → 별도 도메인 span 제거, HTTP span 사용 | GenAI·쿼터 표준 span 부재. HTTP 자동 계측으로 위치 구분 충분 |
| SQS 발행·소비 span (이름 P0-11 확정) | `send model-usage-events`, `process model-usage-events` | <https://opentelemetry.io/docs/specs/semconv/messaging/messaging-spans/> | 채택 | `{messaging.operation.name} {destination}` 규칙 |

### 2.2 span 속성·지표 태그

| 우리 현재 이름 | 업계 용어 | 출처(URL) | 권고 | 근거 |
| --- | --- | --- | --- | --- |
| `aiops.run_id` | 표준 부재. 이름 규칙: 점 구분 네임스페이스 + snake_case | <https://opentelemetry.io/docs/specs/semconv/general/naming/> | 변경 → `aiops.agent_run.id` | `http.request.method`와 같은 `<네임스페이스>.<대상>.<속성>` 형태 |
| `aiops.step_kind`, 태그 `step_kind` | `gen_ai.operation.name` (`chat`, `execute_tool`, `invoke_agent`) | <https://github.com/open-telemetry/semantic-conventions-genai/blob/main/docs/registry/attributes/gen-ai.md> | 변경 → `gen_ai.operation.name` | 스텝 종류 = 표준 operation 값 |
| 태그 `model_deployment` | `gen_ai.request.model`, `gen_ai.response.model` | <https://github.com/open-telemetry/semantic-conventions-genai/blob/main/docs/gen-ai/client-inference.md> | 변경 → 요청 별칭 `gen_ai.request.model=aiops-chat-small`, 실제 모델 `gen_ai.response.model=qwen2.5:1.5b` | 별칭과 업스트림 모델 동시 기록 |
| 태그 `tool_name` | `gen_ai.tool.name` | <https://github.com/open-telemetry/semantic-conventions-genai/blob/main/docs/gen-ai/execute-tool.md> | 변경 | 표준 속성 |
| 태그 `outcome`, `error_code` | `error.type` (값 부재 = 성공, 저카디널리티 오류 분류) | <https://opentelemetry.io/docs/specs/semconv/registry/attributes/error/> | 변경 → `error.type` 하나, 값은 오류 코드(`UPSTREAM_TIMEOUT`) | GenAI·HTTP 지표 전부 `error.type`으로 실패 구분 |
| 태그 `downstream` | `server.service.name` (클라이언트 측). `peer.service`, `service.peer.name` 폐기 | <https://opentelemetry.io/docs/specs/semconv/registry/attributes/peer/> | 변경 → `server.service.name` | semconv v1.45.0 기준 |
| 태그 `service` | 리소스 속성 `service.name` | <https://opentelemetry.io/docs/specs/semconv/registry/attributes/service/> | 변경 | 지표 태그가 아니라 리소스 속성 |
| span 속성 `conversation_id` (로그 키 공용) | `gen_ai.conversation.id` | <https://github.com/open-telemetry/semantic-conventions-genai/blob/main/docs/registry/attributes/gen-ai.md> | span 속성만 변경, 로그 키 유지 | 대화 식별자 표준 속성 |
| 에이전트 식별 (P0-11 확정) | `gen_ai.agent.name`, `gen_ai.agent.id` (v0.1.0부터 internal span에서 `gen_ai.agent.id` 제외) | <https://github.com/open-telemetry/semantic-conventions-genai/blob/main/docs/gen-ai/gen-ai-agent-spans.md> | 채택 → `invoke_agent` span에 `gen_ai.agent.name` | `AgentDefinition` 이름 기록 |
| `tool_call_id` | `gen_ai.tool.call.id` | <https://github.com/open-telemetry/semantic-conventions-genai/blob/main/docs/gen-ai/execute-tool.md> | 채택 (span 속성) | 제공자가 준 툴 호출 ID 연결 |
| 제공자 식별 (P0-11 확정) | `gen_ai.provider.name` well-known 값 `ollama`, `openai` | <https://github.com/open-telemetry/semantic-conventions-genai/blob/main/docs/registry/attributes/gen-ai.md> | 채택 → `ollama` | llm-provider 뒤의 실제 모델 실행 주체 |
| `workspace_id` (baggage) | baggage 키 자유 형식 | <https://www.w3.org/TR/baggage/> | 유지 | 표준 키 부재. 지표 태그 금지 규칙 유지 |

### 2.3 지표

| 우리 현재 이름 | 업계 용어 | 출처(URL) | 권고 | 근거 |
| --- | --- | --- | --- | --- |
| `aiops.agent.runs`, `aiops.agent.run.duration` | `gen_ai.invoke_agent.duration` (histogram, 단위 `s`) | <https://github.com/open-telemetry/semantic-conventions-genai/blob/main/docs/gen-ai/gen-ai-metrics.md> | 변경 → `gen_ai.invoke_agent.duration` 하나 | 건수 = histogram count, 실패 = `error.type` |
| 실행당 스텝 수 (P0-11 확정) | `gen_ai.invoke_agent.inference_calls`, `gen_ai.invoke_agent.tool_calls` | <https://github.com/open-telemetry/semantic-conventions-genai/blob/main/docs/gen-ai/gen-ai-metrics.md> | 채택 | `max_steps` 초과·무한 루프 분석 근거 |
| 모델 호출 지연 (P0-11 확정) | `gen_ai.client.inference.duration` | <https://github.com/open-telemetry/semantic-conventions-genai/blob/main/docs/gen-ai/client-inference.md> | 채택 | v0.1.0에서 `gen_ai.client.operation.duration` 대체 |
| 토큰 사용량 (P0-11 확정) | 호출별 `gen_ai.client.inference.operation.input_tokens`·`output_tokens` (histogram), 누적 `gen_ai.client.inference.usage.input_tokens`·`output_tokens` (counter) | <https://github.com/open-telemetry/semantic-conventions-genai/blob/main/docs/gen-ai/gen-ai-token-metrics.md> | 채택 | `gen_ai.client.token.usage` 폐기 대체 |
| 툴 실행 지연 (P0-11 확정) | `gen_ai.execute_tool.duration` | <https://github.com/open-telemetry/semantic-conventions-genai/blob/main/docs/gen-ai/execute-tool.md> | 채택 | 툴 실행 표준 지표 |
| 모델 서버 지표 | `gen_ai.server.request.duration`, `gen_ai.server.time_to_first_token` | <https://github.com/open-telemetry/semantic-conventions-genai/blob/main/docs/gen-ai/gen-ai-metrics.md> | 미채택 | 모델 서버(Ollama)는 관측 대상 밖 |
| `aiops.quota.reservations` | 표준 부재. 개수 단위(`{reservation}`) counter는 복수형, `total` 금지 | <https://opentelemetry.io/docs/specs/semconv/general/naming/> | 유지 | 업계 용어 부재, 이름 규칙 부합 |
| `aiops.usage.event.duplicates` | 표준 부재. OTel messaging 지표에 중복 전달 구분 속성 부재. 개수 단위 counter는 복수형, `total` 금지 | <https://opentelemetry.io/docs/specs/semconv/general/naming/> | 유지 (ADR-0010) | 멱등 소비자의 중복 판정 건수, 이름 규칙 부합 |
| 하위 HTTP 호출 지표 (P0-11 확정) | `http.client.request.duration`, `http.server.request.duration` (Stable) | <https://opentelemetry.io/docs/specs/semconv/http/http-metrics/> | 채택 | 원인 위치 추적 근거 |
| HikariCP active·pending·timeout | `db.client.connection.count{db.client.connection.state=used\|idle}`, `db.client.connection.pending_requests`, `db.client.connection.timeouts`, `db.client.connection.wait_time` | <https://opentelemetry.io/docs/specs/semconv/db/database-metrics/> | 변경 → 문서·알림 규칙은 OTel 이름, 계측 기본 이름(`hikaricp.connections.*`)은 대응표로 연결 | S03 근거 지표의 표준 이름 |
| SQS 지표 (P0-11 확정) | `messaging.client.sent.messages`, `messaging.client.consumed.messages`, `messaging.process.duration`, `messaging.system.name=aws.sqs` | <https://opentelemetry.io/docs/specs/semconv/messaging/messaging-metrics/> | 채택 | `aws_sqs`는 폐기 값, 현행 `aws.sqs` (<https://opentelemetry.io/docs/specs/semconv/registry/attributes/messaging/>) |
| SQS 큐 깊이 지표 (ADR-0067) | `aiops.sqs.queue.messages`, 태그 `messaging.destination.name`, `state=visible\|in_flight\|delayed` (SQS 속성 ApproximateNumberOfMessages·NotVisible·Delayed 대응) | <https://docs.aws.amazon.com/AWSSimpleQueueService/latest/APIReference/API_GetQueueAttributes.html> | 채택 | OTel messaging 시맨틱 규약에 큐 깊이 지표 부재, 도메인 접두 `aiops.` 사용 |

## 3. 에이전트·채팅 객체 모델과 상태

### 3.1 출처별 상태 값

| 출처 | 실행 객체: 상태 | 단계·호출 객체 |
| --- | --- | --- |
| OpenAI Assistants (2026-08-26 종료, <https://developers.openai.com/api/docs/deprecations>) | Run: `queued`, `in_progress`, `requires_action`, `cancelling`, `cancelled`, `failed`, `completed`, `incomplete`, `expired` | Run Step 종류 `message_creation`, `tool_calls`. 상태 `in_progress`, `cancelled`, `failed`, `completed`, `expired` |
| OpenAI Responses (<https://github.com/openai/openai-openapi>, openapi.yaml v2.3.0) | Response: `queued`, `in_progress`, `completed`, `failed`, `cancelled`, `incomplete` + `incomplete_details.reason`, `error.code` | 출력 항목 `message`, `function_call`(`call_id`, `name`, `arguments`), `function_call_output` |
| LangGraph SDK (<https://github.com/langchain-ai/langgraph/blob/main/libs/sdk-py/langgraph_sdk/schema.py>) | Run: `pending`, `running`, `error`, `success`, `timeout`, `interrupted`. Thread: `idle`, `busy`, `interrupted`, `error` | — |
| A2A v1.0.1 (<https://github.com/a2aproject/A2A/blob/v1.0.1/specification/a2a.proto>) | Task: `TASK_STATE_SUBMITTED`, `WORKING`, `INPUT_REQUIRED`, `AUTH_REQUIRED`, `COMPLETED`, `FAILED`, `CANCELED`, `REJECTED` | RPC `SendMessage`, `GetTask`, `CancelTask` |
| MCP 2026-07-28 (<https://modelcontextprotocol.io/specification/2026-07-28/server/tools>) | — | `tools/list`, `tools/call` → `CallToolResult`(`content`, `structuredContent`, `isError`). 없는 툴 = 프로토콜 오류, 실행 실패 = `isError: true` |
| AWS Step Functions (<https://docs.aws.amazon.com/step-functions/latest/apireference/API_DescribeExecution.html>) | Execution: `RUNNING`, `SUCCEEDED`, `FAILED`, `TIMED_OUT`, `ABORTED`, `PENDING_REDRIVE` | — |

### 3.2 우리 이름 대조

| 우리 현재 이름 | 업계 용어 | 출처(URL) | 권고 | 근거 |
| --- | --- | --- | --- | --- |
| `AgentRun` | OpenAI Run, LangGraph Run | <https://github.com/langchain-ai/langgraph/blob/main/libs/sdk-py/langgraph_sdk/schema.py> | 유지 | 두 출처 공통 용어 |
| `AgentStep` | OpenAI Run Step | <https://github.com/openai/openai-openapi> | 유지 | 대응 용어 일치, 서비스 안 이름 충돌 부재 |
| `AgentStepKind`: `MODEL_CALL`, `TOOL_CALL` | LangChain `ModelCallLimitMiddleware`·`ToolCallLimitMiddleware`, OTel `inference_calls`·`tool_calls` | <https://docs.langchain.com/oss/python/langchain/middleware/built-in> | 유지 | "model call", "tool call" 모두 업계 용어 |
| `AgentRunStatus.CREATED` | OpenAI `queued`, A2A `SUBMITTED`, LangGraph `pending` | <https://github.com/openai/openai-openapi> | 변경 → `QUEUED` | 대표 벤더 두 API(Assistants Run, Responses) 공통 값 |
| `QUOTA_RESERVED` | 업계 용어 부재 (사가(saga) 중간 상태) | <https://microservices.io/patterns/data/saga.html> | 유지 | 사가 단계 결과를 상태로 기록하는 사가 패턴 관행 |
| `RUNNING` | OpenAI `in_progress`, A2A `WORKING`, LangGraph `running` | <https://github.com/openai/openai-openapi> | 변경 → `IN_PROGRESS` | Run·Run Step·Message·Response 전부 `in_progress` |
| `OUTCOME_UNKNOWN` | 업계 용어 부재. gRPC `DEADLINE_EXCEEDED` 설명: 상태 변경 작업은 성공 완료 뒤에도 이 오류 가능 | <https://grpc.io/docs/guides/status-codes/> | 유지 | 대응 상태 값 부재, 의미 근거만 존재 |
| `REJECTED` | A2A `TASK_STATE_REJECTED` | <https://github.com/a2aproject/A2A/blob/v1.0.1/specification/a2a.proto> | 유지 | 에이전트의 작업 거절 = 정책 거절 |
| `COMPLETED`, `FAILED`, `CANCELLED` | OpenAI `completed`, `failed`, `cancelled` | <https://github.com/openai/openai-openapi> | 유지 | 철자 `cancelled`는 OpenAI 기준 (A2A는 `CANCELED`) |
| `FAILED` + `MAX_STEPS_EXCEEDED` | OpenAI `incomplete` + `incomplete_details.reason`, OpenAI Agents SDK `MaxTurnsExceeded` | <https://github.com/openai/openai-agents-python/blob/main/src/agents/exceptions.py> | 변경 → 상태 `INCOMPLETE` + `incomplete_reason=MAX_STEPS_EXCEEDED` | 한도 도달 ≠ 시스템 장애. 토큰 실제 소비 → 해제(release) 대신 확정(capture) |
| `AgentRunFailureReason`, `failure_reason`, `failure_code` | OpenAI Responses `error`(`code`, `message`), Run `last_error` | <https://github.com/openai/openai-openapi> | 변경 → `error` 객체(`code`, `message`), DB 컬럼·로그 키는 `error_code` | 필드 이름 두 개 혼용 해소, enum은 `ErrorCode` 하나 |
| `AgentStepStatus`, `InvocationStatus`: `STARTED` | OpenAI Run Step `in_progress` | <https://github.com/openai/openai-openapi> | 변경 → `IN_PROGRESS` | Run과 같은 어휘 |
| `SUCCEEDED` | OpenAI Run Step `completed` (Step Functions는 `SUCCEEDED`) | <https://github.com/openai/openai-openapi> | 변경 → `COMPLETED` | 한 서비스 안에서 Run `COMPLETED`와 Step `SUCCEEDED` 혼용 해소 |
| `TIMED_OUT` | AWS Step Functions `TIMED_OUT`, LangGraph `timeout` | <https://docs.aws.amazon.com/step-functions/latest/apireference/API_DescribeExecution.html> | 유지 | 시간 초과 전용 상태의 업계 사례 |
| `MessageStatus.PENDING` | OpenAI Message `in_progress` | <https://github.com/openai/openai-openapi> | 변경 → `IN_PROGRESS` | Run 상태와 같은 어휘 |
| `MessageStatus.ACCEPTED` | 업계 용어 부재 (OpenAI Message 상태는 `in_progress`, `incomplete`, `completed` 3종) | <https://github.com/openai/openai-openapi> | 유지 | 사용자 메시지 접수와 응답 완료 구분 |
| `Conversation`, `Message`, `MessageRole` | OpenAI Conversations API `conversation`, 역할 `user`·`assistant`·`system`·`tool` | <https://github.com/openai/openai-openapi> | 유지 | 대문자 enum은 AIP-126 표기 (§6) |
| `ModelInvocation` | AWS Bedrock `InvokeModel`, model invocation logging | <https://docs.aws.amazon.com/bedrock/latest/APIReference/API_runtime_InvokeModel.html> | 유지 | 대표 벤더 용어 일치 |
| `ToolInvocation` | OTel `execute_tool`, 오류 코드 `TOOL_EXECUTION_*` | <https://github.com/open-telemetry/semantic-conventions-genai/blob/main/docs/gen-ai/execute-tool.md> | 변경 → `ToolExecution` | 표준 operation 이름, 기존 오류 코드와 일치 |
| `ToolDefinition`, `input_schema` | MCP `Tool`(`name`, `inputSchema`), OTel `gen_ai.tool.definitions` | <https://github.com/modelcontextprotocol/modelcontextprotocol/blob/main/schema/2026-07-28/schema.ts> | 유지 | 업계 공통 개념 |
| `ToolCall`(`tool_call_id`, `tool_name`, `arguments`) | OpenAI `function_call`(`call_id`, `name`, `arguments`), OTel `gen_ai.tool.call.id` | <https://github.com/openai/openai-openapi> | 유지 | 의미 일치, 필드 접두사는 우리 규칙 |
| `finish_reason`: `STOP`, `TOOL_CALLS`, `LENGTH` | OpenAI Chat `stop`, `tool_calls`, `length`. Anthropic `end_turn`, `tool_use`, `max_tokens` | <https://platform.claude.com/docs/en/build-with-claude/handling-stop-reasons> | 유지 | OpenAI 호환 업스트림(Ollama) 값과 일치 |
| `TokenUsage`: `input_tokens`, `output_tokens` | OTel `gen_ai.usage.input_tokens`, OpenAI Responses·Anthropic `input_tokens`. Chat Completions는 `prompt_tokens`·`completion_tokens` | <https://github.com/open-telemetry/semantic-conventions-genai/blob/main/docs/registry/attributes/gen-ai.md> | 유지 | 표준 우선. llm-gateway가 업스트림 `prompt_tokens`·`completion_tokens` 변환 |
| 로그 키 `completion_tokens`, `prompt_chars` | `output_tokens`, `input_*` | <https://github.com/open-telemetry/semantic-conventions-genai/blob/main/docs/registry/attributes/gen-ai.md> | 변경 → `output_tokens`, `input_chars` | 계약 필드와 같은 어휘 |
| `requires_action`, `INPUT_REQUIRED` | OpenAI Run, A2A | <https://github.com/a2aproject/A2A/blob/v1.0.1/specification/a2a.proto> | 미채택 | 사람 개입 흐름 부재 |

## 4. 게이트웨이·제공자

| 우리 현재 이름 | 업계 용어 | 출처(URL) | 권고 | 근거 |
| --- | --- | --- | --- | --- |
| `model-gateway` | AI gateway (Kong, Cloudflare, Envoy, Azure APIM, Portkey), LLM Gateway (LiteLLM). LiteLLM·Portkey는 AI gateway 아래에 MCP Gateway·Agent Gateway를 별도 제품으로 구분 | <https://docs.litellm.ai/docs/simple_proxy> | 변경 → `llm-gateway` | "model gateway"는 소수 용어. AI gateway는 MCP·에이전트까지 포함하는 상위 범주라 LLM 전용 구성 요소는 LLM gateway. `llm-provider`와 접두사 일치 |
| `llm-provider` | provider (LiteLLM providers, OTel `gen_ai.provider.name`) | <https://docs.litellm.ai/docs/routing> | 유지 | 업계 공통 용어 |
| `ModelDeployment` | Azure OpenAI deployment(코드에서 쓰는 배포 이름), LiteLLM deployments(`model_list` 항목) | <https://learn.microsoft.com/en-us/azure/ai-foundry/openai/how-to/create-resource> | 유지 | 별칭 → 제공자 엔드포인트·업스트림 모델 묶음 = deployment |
| 요청·응답 필드 `model_deployment` | OpenAI 요청 `model`, LiteLLM 클라이언트 `model`(= `model_name`), OTel `gen_ai.request.model` | <https://docs.litellm.ai/docs/proxy/configs> | 변경 → 요청 `model`, 응답 `model`(실제 응답 모델) | OpenAI 의미 그대로: 요청은 별칭, 응답은 실제 모델 |
| `aiops-chat-small`, `aiops-chat-large` | model alias: LiteLLM "model alias for your deployments"(`model_name`), Ollama `ollama cp`로 기본 모델 이름 별칭 | <https://github.com/ollama/ollama/blob/main/docs/api/openai-compatibility.mdx> | 유지 (용어 "모델 별칭") | 클라이언트 노출 이름과 실행 모델 분리 |
| `qwen2.5:1.5b`, `qwen2.5:3b` | upstream model: LiteLLM `litellm_params.model`, Envoy AI Gateway `modelNameOverride`("Name of the model in the backend") | <https://github.com/envoyproxy/ai-gateway/blob/main/api/v1alpha1/ai_gateway_route.go> | 채택 (용어 "업스트림 모델") | 별칭 → 업스트림 모델 대응 = 모델 매핑 |
| 모델 별칭 매핑 (llm-provider) | LiteLLM `model_list`(`model_name` → `litellm_params.model`), Envoy `modelNameOverride` | <https://docs.litellm.ai/docs/proxy/configs> | 채택 (용어 "모델 매핑", 설정 키 `model_aliases`) | 별칭·업스트림 모델 쌍 한 곳 관리 |
| 업스트림 (Ollama) | upstream: Envoy upstream host·cluster, RFC 9110 504 "upstream server" | <https://www.rfc-editor.org/rfc/rfc9110#section-15.6.5> | 채택 | llm-provider 기준 Ollama = 업스트림 |
| Ollama 엔드포인트 | OpenAI 호환 `/v1/chat/completions`, base URL `http://localhost:11434/v1/`(Ollama 기본 포트, 이 프로젝트는 11435) | <https://github.com/ollama/ollama/blob/main/docs/api/openai-compatibility.mdx> | 채택 | llm-provider 전달 대상 |
| 모델 배포 선택 | routing: LiteLLM Router, Envoy `AIGatewayRoute`·`AIServiceBackend` | <https://aigateway.envoyproxy.io/docs/concepts/resources> | 유지 (용어 "라우팅"), `Route` 타입 미채택 | 단일 배포라 경로 규칙 불필요 |
| fallback, virtual key, budget | LiteLLM·Portkey·Cloudflare 기능 이름. Portkey Virtual Keys는 Deprecated (Model Catalog로 이전) | <https://portkey.ai/docs/product/ai-gateway> | 미채택 (도입 시 LiteLLM 용어) | Phase 0 범위 밖 |
| `/v1/model-invocations` | 게이트웨이 대부분 OpenAI 호환 `/v1/chat/completions` 노출 | <https://docs.litellm.ai/docs/simple_proxy> | 유지 | `run_id`·`reservation_id` 같은 도메인 메타데이터 필수. Bedrock `InvokeModel` 선례 |

## 5. 쿼터·사용량

| 우리 현재 이름 | 업계 용어 | 출처(URL) | 권고 | 근거 |
| --- | --- | --- | --- | --- |
| `TokenQuota` | quota (AWS Service Quotas). OpenAI는 기간 예산 초과 `insufficient_quota`와 창 단위 `rate_limit_exceeded`(RPM·TPM) 구분 | <https://platform.openai.com/docs/guides/error-codes> | 유지 | 기간 한도 = quota, 창 단위 속도 제한 = rate limit |
| `QuotaReservation`, `reserve` | microservices.io 사가 예시 "reserve credit", Stripe "place a hold" | <https://microservices.io/patterns/data/saga.html> | 유지 | 사가 문헌 용어 |
| `settle`, `SETTLED`, `settleReservation` | Stripe capture: 승인액 일부 capture 시 남은 금액 자동 release | <https://docs.stripe.com/payments/place-a-hold-on-a-payment-method> | 변경 → `capture`, `CAPTURED`, `captureReservation` | 실제 사용량 확정 + 잔여 반환 = partial capture. settle은 결제에서 capture 뒤 정산 단계, OTel messaging에서 메시지 확인(`settle`) 의미라 충돌 |
| `release`, `RELEASED` | Stripe: PaymentIntent 취소 시 hold 금액 release | <https://docs.stripe.com/payments/place-a-hold-on-a-payment-method> | 유지 | 같은 출처의 반대 동작 |
| `EXPIRED` | Stripe: capture 전 authorization 만료(`capture_before`) | <https://docs.stripe.com/payments/place-a-hold-on-a-payment-method> | 유지 | hold 만료 용어 |
| `limit_tokens`, `used_tokens`, `reserved_tokens` | OpenAI `x-ratelimit-limit-*`, Anthropic `anthropic-ratelimit-*-limit` | <https://platform.claude.com/docs/en/api/rate-limits> | 유지 | limit 용어 일치 |
| `available_tokens` | remaining: OpenAI `x-ratelimit-remaining-tokens`, Anthropic `anthropic-ratelimit-input-tokens-remaining`, IETF RateLimit `r`(remaining) | <https://datatracker.ietf.org/doc/draft-ietf-httpapi-ratelimit-headers/> | 변경 → `remaining_tokens` | 표준 초안·두 벤더 공통 |
| `period_start`, `period_end` | Stripe billing period, meter 집계 기간 | <https://docs.stripe.com/billing/subscriptions/usage-based/meters/configure> | 유지 | 기간 집계 용어 |
| `ModelUsageRecorded` | Stripe meter event(`event_name`, `identifier`로 중복 방지) | <https://docs.stripe.com/billing/subscriptions/usage-based/meters/configure> | 유지 | 과거형 사건 이름 규칙(§5.3) 우선, 의미는 meter event 대응 |
| `processed_event` (테이블) | idempotent consumer의 처리 메시지 ID 기록 테이블(`PROCESSED_MESSAGES`) | <https://microservices.io/patterns/communication-style/idempotent-consumer.html> | 유지 (ADR-0010) | 패턴 문헌의 기록 대상 이름, 이벤트 기준 단수형 테이블 이름 규칙 |
| `recorded_tokens` | 표준 부재. 이벤트 이름 `ModelUsageRecorded`의 과거분사 대응 | <https://docs.stripe.com/billing/subscriptions/usage-based/meters/configure> | 유지 (ADR-0010) | 이벤트 기록 사용량 합계와 쿼터 반영 사용량(`used_tokens`) 구분 |
| token bucket, credits | Anthropic rate limit = token bucket, Stripe billing credits, OpenAI credit balance | <https://docs.stripe.com/billing/subscriptions/usage-based/billing-credits> | 미채택 | 기간 쿼터 모델이라 대상 외 |

## 6. HTTP API 규약

### 6.1 오류 형식

| 우리 현재 이름 | 업계 용어 | 출처(URL) | 권고 | 근거 |
| --- | --- | --- | --- | --- |
| design-conventions §5.4 자체 봉투(`code`, `category`, `message`, `request_id`, `trace_id`) | RFC 9457 Problem Details `application/problem+json`: `type`, `title`, `status`, `detail`, `instance` + 확장 멤버 | <https://www.rfc-editor.org/rfc/rfc9457> | 변경 → RFC 9457 + 확장 `code`, `category`, `request_id`, `trace_id` (contracts/http/common.yaml은 이미 반영) | 표준 형식. Zalando도 MUST 규칙 |
| `message` | `detail` (발생 건 설명) | <https://www.rfc-editor.org/rfc/rfc9457> | 변경 → `detail` | 표준 멤버 이름 |
| `type: about:blank` + `title: "Quota exceeded"` (common.yaml 예시) | `about:blank`이면 `title` = HTTP 상태 문구 | <https://www.rfc-editor.org/rfc/rfc9457> | 변경 → `title: "Too Many Requests"`, 종류 구분은 `code` | RFC 9457 §4.2.1 SHOULD |
| `code` 값 `SCREAMING_SNAKE_CASE` | Google AIP-193 `ErrorInfo.reason`: `[A-Z][A-Z0-9_]+[A-Z0-9]`, 63자 이하. OpenAI·Stripe도 `code` 멤버 | <https://google.aip.dev/193> | 유지 (63자 이하 검사 추가) | 표기 규칙 일치 |
| `category`: `POLICY_REJECTION`, `SYSTEM_FAILURE` | 업계 용어 부재 | <https://google.aip.dev/193> | 유지 | 장애 분석용 도메인 분류 |
| `UPSTREAM_TIMEOUT` (504) | Envoy 응답 본문 "upstream request timeout" + 플래그 `UT`, RFC 9110 504 "upstream server", gRPC `DEADLINE_EXCEEDED`, Anthropic `timeout_error`(504) | <https://github.com/envoyproxy/envoy/blob/main/source/common/router/router.cc> | 유지 | 프록시 업계 표현 그대로 |
| `UPSTREAM_UNAVAILABLE` (502·503) | gRPC `UNAVAILABLE`, RFC 9110 502·503 | <https://grpc.io/docs/guides/status-codes/> | 유지 | 의미 일치 |
| `QUOTA_EXCEEDED` (429) | gRPC `RESOURCE_EXHAUSTED`("per-user quota"), OpenAI 429 `insufficient_quota` | <https://grpc.io/docs/guides/status-codes/> | 유지 | 쿼터 소진 = 429 관행 |
| `INTERNAL_ERROR` (500) | gRPC `INTERNAL`, Anthropic `api_error` | <https://grpc.io/docs/guides/status-codes/> | 유지 | 의미 일치 |
| `ILLEGAL_STATUS_TRANSITION` (409) | RFC 9110 409 "conflict with the current state of the target resource" | <https://www.rfc-editor.org/rfc/rfc9110#section-15.5.10> | 유지 | 상태 충돌 = 409 |
| `IDEMPOTENCY_KEY_REUSED` (409) | IETF Idempotency-Key draft-09: 같은 키 + 다른 본문 422, 처리 중 재요청 409, 키 누락 400 | <https://datatracker.ietf.org/doc/draft-ietf-httpapi-idempotency-key-header/> | 변경 → `IDEMPOTENCY_KEY_REUSED` 409 → 422, `IDEMPOTENCY_REQUEST_IN_PROGRESS`(409) 추가 | 초안 상태 코드 배정 |
| `MODEL_DEPLOYMENT_NOT_FOUND` | 요청 필드 `model` (§4) | <https://github.com/openai/openai-openapi> | 변경 → `MODEL_NOT_FOUND` | 요청 필드 이름과 일치 |

### 6.2 헤더·페이지·경로

| 우리 현재 이름 | 업계 용어 | 출처(URL) | 권고 | 근거 |
| --- | --- | --- | --- | --- |
| `Idempotency-Key` | IETF draft-09 (2026-11-21), Stripe `Idempotency-Key` | <https://datatracker.ietf.org/doc/draft-ietf-httpapi-idempotency-key-header/> | 유지 | 표준 초안 |
| `traceparent` | W3C Trace Context (Recommendation, 2021-11-23) | <https://www.w3.org/TR/trace-context/> | 유지 | 표준 |
| `baggage` | W3C Baggage (Candidate Recommendation Snapshot, 2024-05-30) | <https://www.w3.org/TR/baggage/> | 유지 | 표준 후보 |
| `X-Request-Id` | 비표준 관행, Envoy `x-request-id` | <https://www.envoyproxy.io/docs/envoy/latest/configuration/http/http_conn_man/headers> | 유지 | 프록시 업계 관행 |
| `page_size`, `page_token`, `next_page_token` | Google AIP-158. OpenAI `limit`·`after`·`has_more`, Stripe `limit`·`starting_after` | <https://google.aip.dev/158> | 유지 | 같은 순위 충돌, 채택 계열 유지 |
| 경로 `/v1/agent-runs` (복수, kebab-case) | Zalando: MUST kebab-case 경로 세그먼트, MUST 복수 리소스 이름. OpenAI·Stripe는 snake_case 경로 | <https://opensource.zalando.com/restful-api-guidelines/> | 유지 | 가이드 MUST 규칙 |
| JSON 필드 snake_case | Zalando snake_case 속성, OpenAI·Stripe snake_case | <https://opensource.zalando.com/restful-api-guidelines/> | 유지 | 다수 출처 일치 |
| 상태 전이 하위 경로 `/cancel`, `/release` | Stripe `POST /v1/payment_intents/{id}/capture`·`/cancel`, OpenAI `/runs/{id}/cancel`. AIP-136은 `:cancel` | <https://docs.stripe.com/api/payment_intents/capture> | 유지 (`/settle` → `/capture`) | 벤더 API 관행 |
| enum 값 대문자 | Google AIP-126 `UPPER_SNAKE_CASE`. OpenAI·Stripe는 소문자 | <https://google.aip.dev/126> | 유지 | AIP 계열 일관성 |
| operationId `startAgentRun` | OpenAI `createRun`, AIP-133 Create | <https://google.aip.dev/133> | 변경 → `createAgentRun` | 컬렉션 POST = create |
| operationId `sendMessage`, `invokeModel`, `executeTool` | A2A `SendMessage`, Bedrock `InvokeModel`, OTel `execute_tool` | <https://github.com/a2aproject/A2A/blob/v1.0.1/specification/a2a.proto> | 유지 | 각 출처 동사 일치 |

## 7. 분산 패턴 어휘

| 우리 현재 이름 | 업계 용어 | 출처(URL) | 권고 | 근거 |
| --- | --- | --- | --- | --- |
| 오케스트레이션 사가, `AgentRunSaga` | saga orchestration | <https://docs.aws.amazon.com/prescriptive-guidance/latest/cloud-design-patterns/saga-orchestration.html> | 유지 | AWS·microservices.io 공통 |
| 보상 | compensating transaction | <https://learn.microsoft.com/en-us/azure/architecture/patterns/compensating-transaction> | 유지 | 표준 패턴 이름 |
| Outbox | transactional outbox | <https://microservices.io/patterns/data/transactional-outbox.html> | 유지 | 표준 패턴 이름 |
| 멱등 소비자 | idempotent consumer | <https://microservices.io/patterns/communication-style/idempotent-consumer.html> | 유지 | 표준 패턴 이름 |
| 하위 호출별 격벽(bulkhead) | bulkhead | <https://learn.microsoft.com/en-us/azure/architecture/patterns/bulkhead> | 유지 | 표준 패턴 이름 |
| timeout 예산 | Envoy timeout budget 지표(`upstream_rq_timeout_budget_percent_used`), gRPC deadline 전파 | <https://www.envoyproxy.io/docs/envoy/latest/configuration/upstream/cluster_manager/cluster_stats> | 유지, 전파 규칙은 "deadline 전파" 병기 | 두 용어 모두 업계 사용 |
| 지수 백오프 + 지터 | exponential backoff with jitter | <https://aws.amazon.com/builders-library/timeouts-retries-and-backoff-with-jitter/> | 유지 | AWS 용어 |
| 대사(reconcile) | reconcile (Kubernetes controller), reconciliation (Stripe payouts) | <https://kubernetes.io/docs/concepts/architecture/controller/> | 유지 | 업계 공통 동사 |
| 정산(settle) | messaging `settle` = 메시지 처리 완료 통지 | <https://opentelemetry.io/docs/specs/semconv/messaging/messaging-spans/> | 변경 → 확정(capture), §5 | SQS 소비 span과 의미 충돌 |

## 8. 언어·프레임워크 명명

| 우리 현재 이름 | 업계 용어 | 출처(URL) | 권고 | 근거 |
| --- | --- | --- | --- | --- |
| Spring 설정 `aiops.target.<service>.*` | 정규형 kebab-case, `@ConfigurationProperties(prefix=…)` | <https://docs.spring.io/spring-boot/reference/features/external-config.html> | 유지, 키는 kebab-case (`aiops.target.llm-gateway.llm-provider-read-timeout`) | 공식 정규형 |
| Micrometer `aiops.<영역>.<명사>` | 소문자 + 점 구분 | <https://docs.micrometer.io/micrometer/reference/concepts/naming.html> | 유지 (GenAI 지표는 §2.3 OTel 이름 우선) | 공식 규칙 |
| Prometheus 변환 이름 | counter `_total`, 기본 단위 `_seconds`·`_bytes` | <https://prometheus.io/docs/practices/naming/> | 유지, 시간 지표 단위 초 | 공식 규칙. OTel 이름에는 `total` 금지 |
| Python 모듈·함수 | PEP 8 소문자 + 밑줄 | <https://peps.python.org/pep-0008/> | 유지 (`llm_provider`) | 공식 규칙 |
| Java 패키지 `aiops.<service>` | 소문자. 역도메인 접두사는 관례(필수 아님) | <https://docs.oracle.com/javase/specs/jls/se21/html/jls-6.html> | `aiops.<service>` 채택: 공개 배포 없는 단일 저장소, 짧은 프로젝트 이름 접두사로 충돌 회피 | JLS §6.1 |
| operationId camelCase | "common programming naming conventions" 권고 | <https://spec.openapis.org/oas/v3.1.1.html> | 유지 | OAS 3.1 RECOMMENDED |
| SSM `/aiops/target/<service>/<key>` | 계층 이름 `/환경/종류/애플리케이션/데이터`, 최대 15단계 | <https://docs.aws.amazon.com/systems-manager/latest/userguide/sysman-paramstore-hierarchies.html> | 유지 (`/aiops/target/model-gateway/` → `/aiops/target/llm-gateway/`) | 단일 로컬 환경이라 환경 단계 생략 |
| SQS `model-usage-events`, `model-usage-events-dlq` | 이름 규칙: 영숫자·`-`·`_`, 80자 이하. `-dlq` 접미사는 AWS 규정이 아닌 관행 | <https://docs.aws.amazon.com/AWSSimpleQueueService/latest/APIReference/API_CreateQueue.html> | 유지 | 규칙 부합, DLQ 용어는 AWS 문서 용어 (<https://docs.aws.amazon.com/AWSSimpleQueueService/latest/SQSDeveloperGuide/sqs-dead-letter-queues.html>) |

## 9. 테스트 대역(test double) 명명

외부 의존 대체 구현 이름에 `Mock`·`Fake` 금지, 구현 방식 이름 사용. 업계 분류명(Test Double)은 문서 설명에만 사용.

| 우리 현재 이름 | 업계 분류 | 출처(URL) | 권고 | 근거 |
| --- | --- | --- | --- | --- |
| `InMemory*` (예: `InMemoryOrderRepository`) | Fake Object | <https://martinfowler.com/bliki/TestDouble.html> | 유지 | Fowler 예시 자체가 `InMemoryTestDatabase` |
| `Fixed*` (예: 고정 시계) | Test Stub (정해진 응답) | <http://xunitpatterns.com/Test%20Stub.html> | 유지 | JDK `Clock.fixed` 선례 (<https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/time/Clock.html>) |
| `Recording*` (예: 발행 기록 publisher) | Test Spy (호출 기록) | <http://xunitpatterns.com/Test%20Spy.html> | 유지 | Fowler: "Spies are stubs that also record some information" |
| 총칭 | Test Double (Meszaros) | <http://xunitpatterns.com/Test%20Double.html> | 문서 용어 "테스트 대역" | 원저 용어 |

## 10. 변경 권고 목록

| # | 이전 → 이후 | 영향 범위 |
| --- | --- | --- |
| 1 | 서비스 `model-gateway` → `llm-gateway` | `target-system/services/model-gateway/`, Java 패키지 `dev.iip.aip.modelgateway` → `llmgateway`, `contracts/http/model-gateway.openapi.yaml` 파일 이름, `infra/compose.yaml` 서비스 이름, SSM `/aiops/target/model-gateway/*` → `/aiops/target/llm-gateway/*`, `/aiops/target/agent-orchestrator/model-gateway-read-timeout` → `llm-gateway-read-timeout`, target-system.md·design-conventions.md·ADR 본문 |
| 2 | 필드 `model_deployment` → 요청 `model`(별칭), 응답 `model`(업스트림 모델) | `contracts/http/model-gateway.openapi.yaml`, `agent-orchestrator.openapi.yaml`, design-conventions §7 허용 태그 |
| 3 | 이벤트 필드 `model_deployment` → `request_model`, `response_model` 추가 | `contracts/events/model-usage-recorded.v1.schema.json` (필드 삭제·의미 변경이라 v2 또는 v1 출시 전 수정) |
| 4 | 오류 코드 `MODEL_DEPLOYMENT_NOT_FOUND` → `MODEL_NOT_FOUND` | `contracts/http/common.yaml`, `libs/shared-web` |
| 5 | `settle`·`SETTLED`·`settleReservation` → `capture`·`CAPTURED`·`captureReservation`, 경로 `/settle` → `/capture`, 한국어 "정산" → "확정" | `contracts/http/usage-service.openapi.yaml`, `common.yaml` `QuotaReservationStatus`, usage-service·agent-orchestrator 코드, target-system.md §3·§5·§6, design-conventions §5.1·§5.2 |
| 6 | `available_tokens` → `remaining_tokens` | `contracts/http/usage-service.openapi.yaml`, usage-service |
| 7 | `AgentRunStatus`: `CREATED` → `QUEUED`, `RUNNING` → `IN_PROGRESS`, `INCOMPLETE` 추가 | `common.yaml`, agent-orchestrator 도메인·DB `CHECK`, target-system.md §5 상태 그림, design-conventions §4 예시 |
| 8 | `MAX_STEPS_EXCEEDED`: `FAILED` 사유 → `INCOMPLETE` 사유(`incomplete_reason`), 보상 release → capture | agent-orchestrator 사가, `AgentRunFailureReason` 제거 |
| 9 | `failure_reason`, `failure_code` → `error`(`code`, `message`), DB·로그 `error_code` | `agent-orchestrator.openapi.yaml`, `chat-api.openapi.yaml`, design-conventions §4 규칙 7 |
| 10 | `AgentStepStatus`, `InvocationStatus`: `STARTED` → `IN_PROGRESS`, `SUCCEEDED` → `COMPLETED` (`FAILED`, `TIMED_OUT` 유지) | `common.yaml`, agent-orchestrator, target-system.md §5 |
| 11 | `MessageStatus.PENDING` → `IN_PROGRESS` | `common.yaml`, chat-api, target-system.md §3·§5 |
| 12 | `ToolInvocation` → `ToolExecution`, 경로 `/v1/tool-invocations` → `/v1/tool-executions` | `contracts/http/tool-runtime.openapi.yaml`, tool-runtime, target-system.md §1·§4 |
| 13 | operationId `startAgentRun` → `createAgentRun`, `settleReservation` → `captureReservation` | `agent-orchestrator.openapi.yaml`, `usage-service.openapi.yaml` |
| 14 | `IDEMPOTENCY_KEY_REUSED` 409 → 422, `IDEMPOTENCY_REQUEST_IN_PROGRESS`(409) 추가 | `common.yaml` `ErrorCode`·응답 정의, chat-api |
| 15 | span `agent_run` → `invoke_agent {agent_name}`, `agent_step model_call` → `chat {model}`, `agent_step tool_call`·`tool execute` → `execute_tool {tool_name}`, `quota reserve` → HTTP span | target-system.md §8, design-conventions §7 |
| 16 | 속성·태그 `aiops.run_id` → `aiops.agent_run.id`, `step_kind` → `gen_ai.operation.name`, `model_deployment` → `gen_ai.request.model`·`gen_ai.response.model`, `tool_name` → `gen_ai.tool.name`, `outcome`·`error_code` → `error.type`, `downstream` → `server.service.name`, `service` → 리소스 `service.name` | design-conventions §7, 서비스 관측 설정 |
| 17 | 지표 `aiops.agent.runs`·`aiops.agent.run.duration` → `gen_ai.invoke_agent.duration`, 신규 `gen_ai.client.inference.duration`, `gen_ai.client.inference.operation.input_tokens`·`output_tokens`, `gen_ai.execute_tool.duration`, `http.client.request.duration`, `db.client.connection.*` | design-conventions §7, target-system.md §8 |
| 18 | 로그 키 `completion_tokens` → `output_tokens`, `prompt_chars` → `input_chars` | design-conventions §7 |
| 19 | 오류 봉투 → RFC 9457(`message` → `detail`), `about:blank` 예시 `title` → HTTP 상태 문구 | design-conventions §5.4, `common.yaml` 예시, `libs/shared-web` |

### 권고 오류 형식

```http
HTTP/1.1 504 Gateway Timeout
Content-Type: application/problem+json
X-Request-Id: 7f0c3a52-2f0b-4a8e-9d43-0d6f3b0c1a11
```

```json
{
  "type": "about:blank",
  "title": "Gateway Timeout",
  "status": 504,
  "detail": "upstream request timed out",
  "instance": "/v1/conversations/3c1e.../messages",
  "code": "UPSTREAM_TIMEOUT",
  "category": "SYSTEM_FAILURE",
  "request_id": "7f0c3a52-2f0b-4a8e-9d43-0d6f3b0c1a11",
  "trace_id": "4bf92f3577b34da6a3ce929d0e0e4736"
}
```

| 멤버 | 규칙 | 근거 |
| --- | --- | --- |
| `type` | Phase 0은 `about:blank`. 코드별 문서 URI 도입 시 절대 URI | RFC 9457 §3.1.1, §4.2.1 |
| `title` | `about:blank`이면 HTTP 상태 문구 | RFC 9457 §4.2.1 |
| `detail` | 증상만 기재, 원인 추측 금지 | design-conventions §5.4 |
| `code` | `[A-Z][A-Z0-9_]+[A-Z0-9]`, 63자 이하, 추가만 허용 | AIP-193 |
| `category`, `request_id`, `trace_id` | 확장 멤버 | RFC 9457 §3.2 |

유지 항목 요약: `AgentRun`, `AgentStep`, `MODEL_CALL`·`TOOL_CALL`, `QUOTA_RESERVED`, `OUTCOME_UNKNOWN`, `REJECTED`, `COMPLETED`·`FAILED`·`CANCELLED`, `TIMED_OUT`, `ModelInvocation`, `ModelDeployment`, `TokenQuota`, `QuotaReservation`·`reserve`·`release`·`EXPIRED`, `ModelUsageRecorded`, `UPSTREAM_TIMEOUT`, `UPSTREAM_UNAVAILABLE`, `QUOTA_EXCEEDED`, `INTERNAL_ERROR`, `ILLEGAL_STATUS_TRANSITION`, 표준 헤더 4종, AIP-158 페이지 규약, kebab-case 경로, snake_case JSON, `llm-provider`, 모델 별칭 `aiops-chat-small`·`aiops-chat-large`.

## 11. Incident Intelligence 판정 용어

조사일 2026-11-28. 대상: `intelligence/` Phase 1(지문, 반복 판정, 담당자 검토). 출처: 오류 추적(Sentry)과 알림 관리(Prometheus Alertmanager, PagerDuty, Opsgenie) 공식 문서.

| 우리 이름 | 업계 용어 | 출처(URL) | 권고 | 근거 |
| --- | --- | --- | --- | --- |
| 지문 `fingerprint`, `FingerprintMethod` | Sentry fingerprint: "Events with the same fingerprint are grouped together into an issue" | <https://docs.sentry.io/concepts/data-management/event-grouping/> | 유지 | 같은 지문 = 같은 묶음이라는 의미 일치 |
| 지문 방식 `a1`·`a2`·`a2-location` | Sentry fingerprint rules(조건 → 지문 지정), 기본 그룹화 입력 stack trace·exception·message | <https://docs.sentry.io/concepts/data-management/event-grouping/fingerprint-rules/> | 유지 | PROJECT.md §6.2 실험 식별자(A1·A2). `a2-location`의 코드 위치(서비스·로거·예외 클래스)는 Sentry의 stack trace·exception 기준 그룹화와 같은 축 |
| `Incident` (같은 지문 방식·지문의 오류 Event 묶음) | Sentry issue, Alertmanager group(`group_by` 라벨 기준 묶음), PagerDuty incident | <https://prometheus.io/docs/alerting/latest/configuration/>, <https://docs.pagerduty.com/incident-management/incidents/alerts> | 유지 | PROJECT.md §5.1 업무 처리 단위. Sentry issue는 코드 결함 단위, Alertmanager group은 알림 발송 단위라 미채택 |
| `ATTACHED` (진행 중 Incident와 같은 지문) | PagerDuty: 같은 `dedup_key`의 열린 alert에 후속 이벤트 적용(deduplicate), Opsgenie: 같은 `alias`의 열린 alert는 새 alert 대신 `Count` 증가, Alertmanager deduplicating | <https://developer.pagerduty.com/docs/send-alert-event>, <https://support.atlassian.com/opsgenie/docs/what-is-alert-de-duplication/>, <https://prometheus.io/docs/alerting/latest/alertmanager/> | 유지, 설명에 "중복 제거(deduplication)" 병기 | 동작 일치. 다만 Event를 버리지 않고 판정 기록과 함께 기존 Incident에 연결하므로 결과 이름은 연결 상태 표현 |
| `REPEAT`, `repeat_of` (종료된 과거 Incident와 같은 지문 → 새 Incident + 과거 연결) | PagerDuty: alert 종료 후 같은 `dedup_key` 트리거 이벤트는 새 alert 생성. Sentry Regressed: "A resolved issue that's come up again" | <https://developer.pagerduty.com/docs/send-alert-event>, <https://docs.sentry.io/product/issues/states-triage/> | 유지 | Sentry regression은 같은 issue 재개라 동작 차이. 새 Incident 생성은 PagerDuty 동작과 일치. 기획서 용어 "반복 이슈" 유지 |
| `NEW` | Sentry issue 상태 New | <https://docs.sentry.io/product/issues/states-triage/> | 유지 | 같은 의미(첫 등장) |
| `IGNORED` (정책 거절, Incident 미생성) | PagerDuty Event Orchestration suppress: incident 미생성·담당자 미통지, alert는 조회 가능 | <https://support.pagerduty.com/main/docs/event-orchestration> | 유지 | 동작(판정 기록 보존, Incident 미생성)은 suppress와 일치. suppress는 알림 억제 어휘라 "분석 대상 아님" 판정 표현에 IGNORED 유지. Alertmanager silence(시간 한정 음소거)·inhibition(다른 알림 발생 중 억제)은 의미 차이 |
| `Judgment`, `Decision` (Event 1건의 판정 기록·결과) | 업계 용어 부재 (Sentry·PagerDuty는 그룹화 결과를 Event별 객체로 미보존) | — | 유지, 업계 용어 부재 | 처리 시간·LLM 토큰을 실험 측정 단위로 저장하는 도메인 객체 (PROJECT.md §5 처리 방식 표) |
| `Review`, 검토 대상 NEW·REPEAT, `CONFIRMED`·`REJECTED` | Sentry `is:for_review`: 검토 표시 전 new·regressed issue | <https://docs.sentry.io/product/issues/states-triage/> | 유지 | 검토 대상 범위(새로 생긴 묶음과 재발 묶음)가 Sentry와 일치 |
| 방식 `a4`, `IncidentTextMatcher`, `incident_document`, `match_score` | PROJECT.md §6.2 A4(텍스트 검색), PostgreSQL full text search `tsvector`·`ts_rank_cd`(cover density ranking) | <https://www.postgresql.org/docs/current/textsearch-controls.html#TEXTSEARCH-RANKING> | 유지 | 기획서 실험 식별자. 검색 대상 = Incident 문서(시간 범위 로그), 점수 이름은 PostgreSQL 순위 함수 결과(rank)와 구분해 판정 기준값 의미의 `match_score` |
| 지문 방식 `a7` (a2 + 원인 후보) | PROJECT.md §6.2 A7 "Trace 및 Metric 기반 원인 분석" | — | 유지 | 기획서 실험 식별자. 원인 후보 = (서비스, 연산, 오류 유형) |
| `DEFERRED` (원인 후보 근거 부족, Incident 미생성) | 업계 용어 부재 (Sentry·PagerDuty 그룹화는 모든 이벤트를 묶음에 배정) | — | 유지, 업계 용어 부재 | PROJECT.md §5 "판단 보류"와 Coverage 정의(판단 보류 없이 결과를 반환한 비율)의 직역. 평가기는 결정 4종 밖의 값을 판단 보류로 집계 |
| `evidence` 패키지, `EventEvidence`, `RootCauseCandidate` | PROJECT.md §5 Evidence("분석에 사용된 관측 가능한 근거")·Root Cause. OpenTelemetry `error.type`(오류 유형 속성) | <https://opentelemetry.io/docs/specs/semconv/attributes-registry/error/> | 유지 | 기획서 도메인 용어. 후보(candidate) = 검증 전 원인 추정, Phase 3 이후 Hypothesis와 구분 |
| 원인 후보 연산: `http.route`, `rpc.service`/`rpc.method`, `db.query.summary`, `gen_ai.operation.name` | OpenTelemetry semantic conventions 속성 이름 그대로 사용 | <https://opentelemetry.io/docs/specs/semconv/http/http-spans/>, <https://opentelemetry.io/docs/specs/semconv/gen-ai/gen-ai-spans/> | 유지 | 계측 속성과 같은 이름이라 근거 span과 직접 대응 |
| 지표 신호 `POOL_SATURATION`·`CLIENT_TIMEOUT`·`SERVER_ERROR`·`LATENCY_SHIFT`, 연산 `db.client.connection pool=<pool>` | USE method(Utilization·Saturation·Errors), OpenTelemetry `db.client.connection.*` 지표 | <https://www.brendangregg.com/usemethod.html>, <https://opentelemetry.io/docs/specs/semconv/database/database-metrics/> | 유지 | 포화(saturation)를 오류보다 원인 쪽으로 보는 USE 순서를 신호 우선순위로 사용 |

### `classify` 이름 결정

| 대상 | 결정 | 근거 |
| --- | --- | --- |
| CLI `classify`, `ClassifyEvents`, `ClassificationReport` | 유지 | 결과가 닫힌 범주(NEW·REPEAT·ATTACHED·IGNORED, a7은 판단 보류 DEFERRED 추가) 중 하나 배정 = 분류. 대안 `correlate`·`group`·`dedupe`는 ATTACHED(묶기)나 ATTACHED·REPEAT(중복)만 설명하고 NEW·IGNORED 미포함. `judge`는 산출 객체 `Judgment`와 맞지만 CLI 동사 변경 시 실험 보고서 0007 재현 명령(`make intel ARGS="classify --method $m --reset"`)·ADR-0013·Makefile 안내와 불일치(R3 재현성) |
| 문서 용어 "반복 판정" | 유지, 코드 대응 고정 | "반복 판정" = `classify` 명령(`ClassifyEvents` 실행), "판정" = `Judgment` 1건, "판정 결과" = `Decision` |

## 12. 온톨로지 어휘 (ADR-0078)

| 개념 | 채택 용어 | 출처 |
| --- | --- | --- |
| 개념 집합 | `Class` | W3C OWL 2, RDFS |
| 관계 | `ObjectProperty` (역관계 `inverse_of`) | W3C OWL 2 |
| 값 속성 | `DatatypeProperty` | W3C OWL 2 |
| 개체 | `Individual` | W3C OWL 2 |
| 상하위 관계 | `subClassOf` | W3C RDFS |

## 결정 적용 기록 (2026-11-27)

이름 정리 명세(A–E)의 적용 결과. 결정 근거는 §1 원칙과 §3–§9 대조표, 이력은 §10 권고 목록.

### 적용 항목

| 구분 | 이전 | 이후 | 비고 |
| --- | --- | --- | --- |
| Gradle | 루트 `aip`, `:libs:service-kit`, `:libs:architecture-rules`, `:libs:contract-testing` | 루트 `aiops-target`, `:libs:shared-web`, `:libs:arch-rules`, `:libs:contract-test` | `rootProject.name` |
| 패키지 | `aiops.servicekit`, `aiops.architecture`, `aiops.contracttesting`, `aiops.<서비스>` | `aiops.target.shared.web`, `aiops.target.shared.archrules`, `aiops.target.shared.contracttest`, `aiops.target.<서비스>` | Python 패키지 `llm_provider` 유지 |
| 서비스 구조 | `support/` | `config/`(설정·Bean 구성), `web/`(오류 어댑터·`ErrorCode`), 테스트 `fixture/`(테스트 대역) | ArchUnit 금지 패키지에 `support` 추가 |
| 공용 웹 | 5개 서비스 복제: `ProblemExceptionHandler`, `RequestIdFilter`, 멱등성 예외 2종 | `aiops.target.shared.web` 1곳. 서비스 `web/`의 얇은 어댑터가 공통 기반 상속 | 서비스별 도메인 예외 매핑만 서비스 소유 |
| 오류 본문 | `Problem` | `ProblemDetail`, 상수 `CONTENT_TYPE` | RFC 9457 용어 |
| 헤더 상수 | `StandardHeaders` | `HeaderNames` | 상수 모음 관례 |
| 미디어 타입 | `MediaTypes` | 삭제, `ProblemDetail.CONTENT_TYPE`으로 흡수 | 상수 1개 클래스 |
| 멱등 저장 | `IdempotencyRecords`(llm-gateway 클래스, tool-runtime 인터페이스), `BoundedMemoryIdempotencyRecords` | `IdempotencyStore`(인터페이스), `InMemoryIdempotencyStore`(구현) | 두 서비스 이름 통일 |
| 도구 목록 | `ToolRegistry.listDefinitions()` | `listTools()` | MCP `tools/list` 용어 |
| 상태 어휘 | `settled`, `unsettled` | `resolved`, `unresolved` | 계약 `capture` 용어와 구분 |
| 설정 접두사 | `aip.*` | `aiops.target.*` | 예: `aiops.target.downstream.llm-provider.read-timeout` |
| 환경 변수 | `AIP_*` | `AIOPS_TARGET_*` | |
| SSM 경로 | `/aip/<서비스>/<키>` | `/aiops/target/<서비스>/<키>` | |
| 지표 | `aip.usage_events.duplicates`, `aip.quota.reservations`, `aip.agent.*` | `aiops.usage.event.duplicates`(Prometheus `aiops_usage_event_duplicates_total`), `aiops.quota.reservations`, `aiops.agent.*` | Micrometer 점 표기 |
| span 속성·로그 키 | `aip.agent_run.id`, `aip.*` | `aiops.agent_run.id`, `aiops.*` | |
| 모델 별칭 | `aip-chat-small`, `aip-chat-large` | `aiops-chat-small`, `aiops-chat-large` | 호스트 Ollama 매핑 설정 동시 변경 |
| 인프라 스크립트 | `infra/aws/init/ready.d/01-aip-resources.sh` | `01-aiops-target-resources.sh` | |
| 문서 용어 | 가정값, 발화, 결과 불명, 수단, 가정 시나리오, 절째, AIP | 초기값, 메시지, 결과 미확인, 구현 방식, 검토한 대안, 삭제, target·대상 시스템 | 대사·사가·격벽·테스트 대역은 첫 등장에 영문 병기 |

### 유지 결정

| 이름 | 결정 | 근거 |
| --- | --- | --- |
| `CANCELLED` | 유지 | OpenAI Responses의 `cancelled`와 일치. 계약·DB `CHECK` 변경 비용 대비 이득 미해당. 이름 변경은 계약 버전 변경과 데이터 마이그레이션을 동반 |
| `IllegalStatusTransitionException`, `ContractEnumAssertions`, `ContractSchemas` | 유지 | 설명적 이름 |
| `TokenQuota`, `QuotaReservation`, `ModelInvocation`, `ToolExecution`, `AgentRun`, `AgentStep` | 유지 | 계약 용어와 일치 |
| SQS `model-usage-events`, Compose 서비스명, DB 이름 | 유지 | 인프라 식별자 변경 비용 대비 이득 미해당 |
| Dockerfile 사용자 `aip`, Compose 프로젝트 이름 `aip` | `aiops`로 변경 (2026-11-29) | 프로젝트 이름과 통일. 새 Compose 프로젝트는 새 볼륨 생성, 옛 `aip_*` 볼륨은 삭제 없이 잔존 |

### 인프라 적용

SSM 경로와 모델 별칭이 바뀌므로 Floci·PostgreSQL 볼륨 재생성 (`docker compose down -v` 후 기동). Flyway V1·V2 파일 편집 금지 (체크섬 유지, V1 CHECK 제약 유효).

- V2 시드 에이전트 정의의 옛 모델 별칭 `aip-chat-small`: agent-orchestrator `V3__rename_model_alias.sql`로 `aiops-chat-small` 정합
