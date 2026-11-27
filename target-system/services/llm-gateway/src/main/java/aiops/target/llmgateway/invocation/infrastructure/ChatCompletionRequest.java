package aiops.target.llmgateway.invocation.infrastructure;

import com.fasterxml.jackson.annotation.JsonInclude;
import com.fasterxml.jackson.annotation.JsonProperty;
import java.util.List;
import java.util.Map;

/** 제공자 요청 본문 {@code POST /v1/chat/completions} (Chat Completions 호환 형태). null 필드 생략. */
@JsonInclude(JsonInclude.Include.NON_NULL)
record ChatCompletionRequest(
        @JsonProperty("model") String model,
        @JsonProperty("messages") List<Message> messages,
        @JsonProperty("tools") List<Tool> tools,
        @JsonProperty("max_tokens") Integer maxTokens,
        @JsonProperty("stream") boolean stream) {

    @JsonInclude(JsonInclude.Include.NON_NULL)
    record Message(
            @JsonProperty("role") String role,
            @JsonProperty("content") String content,
            @JsonProperty("tool_call_id") String toolCallId,
            @JsonProperty("tool_calls") List<ToolCallBody> toolCalls) {}

    @JsonInclude(JsonInclude.Include.NON_NULL)
    record Tool(
            @JsonProperty("type") String type,
            @JsonProperty("function") FunctionDefinition function) {}

    @JsonInclude(JsonInclude.Include.NON_NULL)
    record FunctionDefinition(
            @JsonProperty("name") String name,
            @JsonProperty("description") String description,
            @JsonProperty("parameters") Map<String, Object> parameters) {}
}
