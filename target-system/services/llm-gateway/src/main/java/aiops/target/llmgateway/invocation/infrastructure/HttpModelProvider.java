package aiops.target.llmgateway.invocation.infrastructure;

import aiops.target.llmgateway.invocation.domain.FinishReason;
import aiops.target.llmgateway.invocation.domain.ModelCompletion;
import aiops.target.llmgateway.invocation.domain.ModelMessage;
import aiops.target.llmgateway.invocation.domain.ModelNotFoundException;
import aiops.target.llmgateway.invocation.domain.ModelPrompt;
import aiops.target.llmgateway.invocation.domain.ModelProvider;
import aiops.target.llmgateway.invocation.domain.ModelProviderFailedException;
import aiops.target.llmgateway.invocation.domain.ModelTool;
import aiops.target.llmgateway.invocation.domain.ProviderFailure;
import aiops.target.llmgateway.invocation.domain.TokenUsage;
import aiops.target.llmgateway.invocation.domain.ToolCall;
import aiops.target.llmgateway.invocation.domain.Traceparent;
import aiops.target.shared.web.HeaderNames;
import aiops.target.shared.web.client.JdkHttpClients;
import aiops.target.shared.web.client.OutboundFailure;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.time.Duration;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Objects;
import java.util.Optional;
import java.util.function.Supplier;
import tools.jackson.core.JacksonException;
import tools.jackson.core.type.TypeReference;
import tools.jackson.databind.DeserializationFeature;
import tools.jackson.databind.json.JsonMapper;

/**
 * LLM 제공자 HTTP 클라이언트: {@code POST {base-url}/v1/chat/completions} (Chat Completions 호환 형태).
 *
 * <ul>
 *   <li>격벽: 이 제공자 전용 JDK {@link HttpClient} 인스턴스 (커넥션 풀·실행 스레드 분리)
 *   <li>timeout: connect timeout은 클라이언트, read timeout은 요청 전체(연결·응답 헤더·본문 수신) 상한
 *   <li>재시도 없음 (Phase 0 모델 호출 재시도 금지, 중복 과금 방지)
 *   <li>요청 모델 별칭 그대로 전달: 별칭 → 업스트림 모델 매핑은 llm-provider 한 곳 관리
 *   <li>실제 업스트림 모델 이름: 응답 헤더 {@code X-Upstream-Model}, 부재 시 요청 모델 별칭 (응답 본문 {@code model}은 별칭)
 * </ul>
 */
public final class HttpModelProvider implements ModelProvider {

    static final String CHAT_COMPLETIONS_PATH = "/v1/chat/completions";

    /** llm-provider 응답 헤더: 실제 업스트림 모델 이름. */
    static final String UPSTREAM_MODEL_HEADER = "X-Upstream-Model";

    /** 이벤트 스키마 {@code response_model} 최대 길이. */
    static final int MAX_MODEL_LENGTH = 128;

    private static final TypeReference<Map<String, Object>> JSON_OBJECT = new TypeReference<>() {};

    private final URI endpoint;
    private final Supplier<Duration> readTimeout;
    private final HttpClient httpClient;
    private final JsonMapper jsonMapper;

    public HttpModelProvider(URI baseUrl, Duration connectTimeout, Duration readTimeout) {
        this(baseUrl, connectTimeout, () -> readTimeout);
    }

    public HttpModelProvider(URI baseUrl, Duration connectTimeout, Supplier<Duration> readTimeout) {
        Objects.requireNonNull(baseUrl, "baseUrl must not be null");
        requirePositive(connectTimeout, "connectTimeout");
        Objects.requireNonNull(readTimeout, "readTimeout must not be null");
        this.readTimeout = readTimeout;
        this.endpoint = URI.create(baseUrl.toString().replaceAll("/+$", "") + CHAT_COMPLETIONS_PATH);
        this.httpClient = JdkHttpClients.create(connectTimeout);
        this.jsonMapper = JsonMapper.builder()
                .disable(DeserializationFeature.FAIL_ON_UNKNOWN_PROPERTIES)
                .build();
    }

    /** 적용 중인 read timeout. */
    public Duration readTimeout() {
        return requirePositive(readTimeout.get(), "readTimeout");
    }

    @Override
    public ModelCompletion complete(ModelPrompt prompt, Optional<Traceparent> traceparent) {
        Duration timeout = readTimeout();
        HttpRequest.Builder request = HttpRequest.newBuilder(endpoint)
                .timeout(timeout)
                .header("Content-Type", "application/json")
                .header("Accept", "application/json")
                .POST(HttpRequest.BodyPublishers.ofByteArray(jsonMapper.writeValueAsBytes(toRequest(prompt))));
        traceparent.ifPresent(value -> request.header(HeaderNames.TRACEPARENT, value.value()));
        HttpResponse<byte[]> response = send(request.build(), timeout);
        int status = response.statusCode();
        if (status >= 200 && status < 300) {
            return toCompletion(response.body(), upstreamModel(prompt, response));
        }
        throw errorResponse(prompt, status, response.body());
    }

    /**
     * 요청 전체(연결·헤더·본문 수신) 상한 = read timeout. 상한 경과 시 교환 취소 후 TIMED_OUT. 헤더 이후 본문 정체의 무기한
     * 스레드 점유 방지.
     */
    private HttpResponse<byte[]> send(HttpRequest request, Duration timeout) {
        try {
            return JdkHttpClients.send(httpClient, request, timeout);
        } catch (OutboundFailure e) {
            throw failureOf(e);
        }
    }

    /** 헤더 {@code X-Upstream-Model} 값. 부재·공백이면 요청 모델 별칭. 이벤트 스키마 상한 초과는 해석 불가 응답. */
    private static String upstreamModel(ModelPrompt prompt, HttpResponse<?> response) {
        String header = response.headers()
                .firstValue(UPSTREAM_MODEL_HEADER)
                .map(String::strip)
                .orElse("");
        if (header.isEmpty()) {
            return prompt.model().value();
        }
        if (header.length() > MAX_MODEL_LENGTH) {
            throw invalidResponse("upstream model header exceeds " + MAX_MODEL_LENGTH + " chars", null);
        }
        return header;
    }

    private static ModelProviderFailedException failureOf(OutboundFailure e) {
        ProviderFailure failure = switch (e.kind()) {
            case CONNECT_TIMED_OUT, CONNECTION_FAILED, INTERRUPTED -> ProviderFailure.UNAVAILABLE;
            case TIMED_OUT -> ProviderFailure.TIMED_OUT;
            case NO_RESPONSE, OTHER -> ProviderFailure.ERROR_RESPONSE;
        };
        return new ModelProviderFailedException(failure, e.getMessage(), e);
    }

    private RuntimeException errorResponse(ModelPrompt prompt, int status, byte[] body) {
        if (status == 404 && "model_not_found".equals(errorCode(body))) {
            return new ModelNotFoundException(prompt.model());
        }
        ProviderFailure failure = switch (status) {
            case 503 -> ProviderFailure.UNAVAILABLE;
            case 504 -> ProviderFailure.TIMED_OUT;
            default -> ProviderFailure.ERROR_RESPONSE;
        };
        return new ModelProviderFailedException(failure, "upstream responded with status " + status);
    }

    private String errorCode(byte[] body) {
        try {
            ChatCompletionResponse.ErrorBody error = jsonMapper.readValue(body, ChatCompletionResponse.ErrorBody.class);
            return error == null || error.error() == null ? null : error.error().code();
        } catch (JacksonException e) {
            return null;
        }
    }

    private ChatCompletionRequest toRequest(ModelPrompt prompt) {
        List<ChatCompletionRequest.Message> messages =
                prompt.messages().stream().map(this::toMessage).toList();
        List<ChatCompletionRequest.Tool> tools = prompt.tools().isEmpty()
                ? null
                : prompt.tools().stream().map(HttpModelProvider::toTool).toList();
        return new ChatCompletionRequest(prompt.model().value(), messages, tools, prompt.maxOutputTokens(), false);
    }

    private ChatCompletionRequest.Message toMessage(ModelMessage message) {
        List<ToolCallBody> toolCalls = message.toolCalls().isEmpty()
                ? null
                : message.toolCalls().stream().map(this::toToolCallBody).toList();
        return new ChatCompletionRequest.Message(
                message.role().name().toLowerCase(Locale.ROOT), message.content(), message.toolCallId(), toolCalls);
    }

    private ToolCallBody toToolCallBody(ToolCall toolCall) {
        String arguments = jsonMapper.writeValueAsString(toolCall.arguments());
        return new ToolCallBody(
                toolCall.toolCallId(),
                ToolCallBody.FUNCTION_TYPE,
                new ToolCallBody.Function(toolCall.toolName(), arguments));
    }

    private static ChatCompletionRequest.Tool toTool(ModelTool tool) {
        return new ChatCompletionRequest.Tool(
                ToolCallBody.FUNCTION_TYPE,
                new ChatCompletionRequest.FunctionDefinition(tool.toolName(), tool.description(), tool.inputSchema()));
    }

    private ModelCompletion toCompletion(byte[] body, String upstreamModel) {
        ChatCompletionResponse response;
        try {
            response = jsonMapper.readValue(body, ChatCompletionResponse.class);
        } catch (JacksonException e) {
            throw invalidResponse("upstream returned unreadable response body", e);
        }
        if (response == null
                || response.model() == null
                || response.model().isBlank()
                || response.choices() == null
                || response.choices().isEmpty()
                || response.choices().getFirst().message() == null
                || response.usage() == null
                || response.usage().promptTokens() == null
                || response.usage().completionTokens() == null) {
            throw invalidResponse("upstream response misses model, choices or usage", null);
        }
        ChatCompletionResponse.Choice choice = response.choices().getFirst();
        List<ToolCall> toolCalls = toToolCalls(choice.message().toolCalls());
        FinishReason finishReason =
                toolCalls.isEmpty() ? finishReasonOf(choice.finishReason()) : FinishReason.TOOL_CALLS;
        // 계약: content null은 TOOL_CALLS 한정. 그 밖의 종료 이유에서 본문 부재는 빈 문자열
        String content = finishReason == FinishReason.TOOL_CALLS
                ? null
                : Objects.requireNonNullElse(choice.message().content(), "");
        TokenUsage usage;
        try {
            usage = new TokenUsage(
                    response.usage().promptTokens(), response.usage().completionTokens());
        } catch (IllegalArgumentException e) {
            throw invalidResponse("upstream response has negative token usage", e);
        }
        return new ModelCompletion(upstreamModel, finishReason, content, toolCalls, usage);
    }

    private List<ToolCall> toToolCalls(List<ToolCallBody> bodies) {
        if (bodies == null || bodies.isEmpty()) {
            return List.of();
        }
        List<ToolCall> toolCalls = new ArrayList<>(bodies.size());
        for (ToolCallBody body : bodies) {
            if (body == null
                    || body.id() == null
                    || body.function() == null
                    || body.function().name() == null) {
                throw invalidResponse("upstream tool call misses id or function name", null);
            }
            toolCalls.add(new ToolCall(
                    body.id(), body.function().name(), arguments(body.function().arguments())));
        }
        return toolCalls;
    }

    private Map<String, Object> arguments(String raw) {
        if (raw == null || raw.isBlank()) {
            return Map.of();
        }
        try {
            Map<String, Object> arguments = jsonMapper.readValue(raw, JSON_OBJECT);
            return arguments == null ? Map.of() : arguments;
        } catch (JacksonException e) {
            throw invalidResponse("upstream tool call arguments are not a JSON object", e);
        }
    }

    private static FinishReason finishReasonOf(String raw) {
        if (raw == null) {
            throw invalidResponse("upstream response misses finish_reason", null);
        }
        return switch (raw) {
            case "stop" -> FinishReason.STOP;
            case "length" -> FinishReason.LENGTH;
            case "tool_calls" -> FinishReason.TOOL_CALLS;
            default -> throw invalidResponse("upstream response has unsupported finish_reason", null);
        };
    }

    private static ModelProviderFailedException invalidResponse(String symptom, Throwable cause) {
        return new ModelProviderFailedException(ProviderFailure.ERROR_RESPONSE, symptom, cause);
    }

    private static Duration requirePositive(Duration value, String name) {
        Objects.requireNonNull(value, name + " must not be null");
        if (value.isNegative() || value.isZero()) {
            throw new IllegalArgumentException(name + " must be positive");
        }
        return value;
    }
}
