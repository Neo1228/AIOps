package aiops.target.chat.conversation.infrastructure;

import aiops.target.chat.conversation.domain.ConversationSummaryGenerator;
import aiops.target.chat.conversation.domain.InputMessage;
import aiops.target.chat.conversation.domain.MessageRole;
import aiops.target.chat.conversation.domain.SummaryGeneration;
import aiops.target.chat.conversation.domain.WorkspaceId;
import aiops.target.shared.web.HeaderNames;
import aiops.target.shared.web.client.JdkHttpClients;
import aiops.target.shared.web.client.OutboundFailure;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.time.Duration;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import tools.jackson.databind.DeserializationFeature;
import tools.jackson.databind.json.JsonMapper;

/** agent-orchestrator {@code POST /v1/conversation-summaries}. 실패 시 예외를 던져 호출자가 추출 요약으로 대체한다. */
public final class HttpConversationSummaryGenerator implements ConversationSummaryGenerator {

    private static final int MAX_OUTPUT_TOKENS = 512;
    private final URI endpoint;
    private final Duration readTimeout;
    private final HttpClient httpClient;
    private final JsonMapper mapper;

    public HttpConversationSummaryGenerator(URI baseUrl, Duration connectTimeout, Duration readTimeout) {
        this.endpoint = URI.create(baseUrl.toString().replaceAll("/+$", "") + "/v1/conversation-summaries");
        this.readTimeout = readTimeout;
        this.httpClient = JdkHttpClients.create(connectTimeout);
        this.mapper = JsonMapper.builder()
                .disable(DeserializationFeature.FAIL_ON_UNKNOWN_PROPERTIES)
                .build();
    }

    @Override
    public SummaryGeneration summarize(WorkspaceId workspaceId, List<InputMessage> messages) {
        Map<String, Object> body = new LinkedHashMap<>();
        body.put("workspace_id", workspaceId.value());
        body.put(
                "messages",
                messages.stream()
                        .map(message -> Map.of(
                                "role",
                                message.role() == MessageRole.USER ? "USER" : "ASSISTANT",
                                "content",
                                message.content()))
                        .toList());
        body.put("max_output_tokens", MAX_OUTPUT_TOKENS);
        HttpRequest request = HttpRequest.newBuilder(endpoint)
                .timeout(readTimeout)
                .header("Content-Type", "application/json")
                .header("Accept", "application/json")
                .header(HeaderNames.IDEMPOTENCY_KEY, UUID.randomUUID().toString())
                .header(HeaderNames.BAGGAGE, "workspace_id=" + workspaceId)
                .POST(HttpRequest.BodyPublishers.ofByteArray(mapper.writeValueAsBytes(body)))
                .build();
        try {
            HttpResponse<byte[]> response = JdkHttpClients.send(httpClient, request, readTimeout);
            if (response.statusCode() / 100 != 2) {
                throw new IllegalStateException("summary request failed: " + response.statusCode());
            }
            @SuppressWarnings("unchecked")
            Map<String, Object> document = mapper.readValue(response.body(), Map.class);
            Object summary = document.get("summary");
            if (!(summary instanceof String text) || text.isBlank()) {
                throw new IllegalStateException("summary response has no summary");
            }
            int promptVersion = document.get("prompt_version") instanceof Number number ? number.intValue() : 1;
            return SummaryGeneration.llm(text, promptVersion);
        } catch (OutboundFailure e) {
            throw new IllegalStateException("summary request failed", e);
        }
    }
}
