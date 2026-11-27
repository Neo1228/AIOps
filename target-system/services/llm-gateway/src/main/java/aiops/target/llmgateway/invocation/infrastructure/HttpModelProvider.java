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
import aiops.target.shared.web.StandardHeaders;
import java.io.IOException;
import java.net.ConnectException;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpConnectTimeoutException;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.net.http.HttpTimeoutException;
import java.time.Duration;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Objects;
import java.util.Optional;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;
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
 * </ul>
 */
public final class HttpModelProvider implements ModelProvider {

    static final String CHAT_COMPLETIONS_PATH = "/v1/chat/completions";

    /** 이벤트 스키마 {@code response_model} 최대 길이. */
    static final int MAX_MODEL_LENGTH = 128;

    private static final TypeReference<Map<String, Object>> JSON_OBJECT = new TypeReference<>() {};

    private final URI endpoint;
    private final Duration readTimeout;
    private final HttpClient httpClient;
    private final JsonMapper jsonMapper;

    public HttpModelProvider(URI baseUrl, Duration connectTimeout, Duration readTimeout) {
        Objects.requireNonNull(baseUrl, "baseUrl must not be null");
        requirePositive(connectTimeout, "connectTimeout");
        this.readTimeout = requirePositive(readTimeout, "readTimeout");
        this.endpoint = URI.create(baseUrl.toString().replaceAll("/+$", "") + CHAT_COMPLETIONS_PATH);
        this.httpClient = HttpClient.newBuilder()
                .version(HttpClient.Version.HTTP_1_1)
                .connectTimeout(connectTimeout)
                .followRedirects(HttpClient.Redirect.NEVER)
                .build();
        this.jsonMapper = JsonMapper.builder()
                .disable(DeserializationFeature.FAIL_ON_UNKNOWN_PROPERTIES)
                .build();
    }

    /** 적용 중인 read timeout. */
    public Duration readTimeout() {
        return readTimeout;
    }

    @Override
    public ModelCompletion complete(ModelPrompt prompt, Optional<Traceparent> traceparent) {
        HttpRequest.Builder request = HttpRequest.newBuilder(endpoint)
                .timeout(readTimeout)
                .header("Content-Type", "application/json")
                .header("Accept", "application/json")
                .POST(HttpRequest.BodyPublishers.ofByteArray(jsonMapper.writeValueAsBytes(toRequest(prompt))));
        traceparent.ifPresent(value -> request.header(StandardHeaders.TRACEPARENT, value.value()));
        HttpResponse<byte[]> response = send(request.build());
        int status = response.statusCode();
        if (status >= 200 && status < 300) {
            return toCompletion(response.body());
        }
        throw errorResponse(prompt, status, response.body());
    }

    /**
     * 요청 전체(연결·헤더·본문 수신) 상한 = read timeout. 상한 경과 시 교환 취소 후 TIMED_OUT. 헤더 이후 본문 정체의 무기한
     * 스레드 점유 방지.
     */
    private HttpResponse<byte[]> send(HttpRequest request) {
        CompletableFuture<HttpResponse<byte[]>> exchange =
                httpClient.sendAsync(request, HttpResponse.BodyHandlers.ofByteArray());
        try {
            return exchange.get(readTimeout.toNanos(), TimeUnit.NANOSECONDS);
        } catch (TimeoutException e) {
            exchange.cancel(true);
            throw new ModelProviderFailedException(ProviderFailure.TIMED_OUT, "upstream request timed out", e);
        } catch (InterruptedException e) {
            exchange.cancel(true);
            Thread.currentThread().interrupt();
            throw new ModelProviderFailedException(ProviderFailure.UNAVAILABLE, "upstream request interrupted", e);
        } catch (ExecutionException e) {
            throw failureOf(e.getCause() == null ? e : e.getCause());
        }
    }

    private static ModelProviderFailedException failureOf(Throwable cause) {
        return switch (cause) {
            case HttpConnectTimeoutException e ->
                new ModelProviderFailedException(ProviderFailure.UNAVAILABLE, "upstream connection timed out", e);
            case HttpTimeoutException e ->
                new ModelProviderFailedException(ProviderFailure.TIMED_OUT, "upstream request timed out", e);
            case ConnectException e ->
                new ModelProviderFailedException(ProviderFailure.UNAVAILABLE, "upstream connection failed", e);
            case IOException e ->
                new ModelProviderFailedException(
                        ProviderFailure.ERROR_RESPONSE, "upstream connection closed without response", e);
            default ->
                new ModelProviderFailedException(ProviderFailure.ERROR_RESPONSE, "upstream request failed", cause);
        };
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

    private ModelCompletion toCompletion(byte[] body) {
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
        if (response.model().length() > MAX_MODEL_LENGTH) {
            throw invalidResponse("upstream response model name exceeds " + MAX_MODEL_LENGTH + " chars", null);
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
        return new ModelCompletion(response.model(), finishReason, content, toolCalls, usage);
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
