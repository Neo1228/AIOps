package aiops.target.llmgateway.invocation.infrastructure;

import com.fasterxml.jackson.annotation.JsonIgnoreProperties;
import com.fasterxml.jackson.annotation.JsonProperty;
import java.util.List;

/** 제공자 응답 본문 (Chat Completions 호환 형태). 사용 필드만 해석, 나머지 무시. */
@JsonIgnoreProperties(ignoreUnknown = true)
record ChatCompletionResponse(
        @JsonProperty("model") String model,
        @JsonProperty("choices") List<Choice> choices,
        @JsonProperty("usage") Usage usage) {

    @JsonIgnoreProperties(ignoreUnknown = true)
    record Choice(
            @JsonProperty("message") Message message,
            @JsonProperty("finish_reason") String finishReason) {}

    @JsonIgnoreProperties(ignoreUnknown = true)
    record Message(
            @JsonProperty("content") String content,
            @JsonProperty("tool_calls") List<ToolCallBody> toolCalls) {}

    @JsonIgnoreProperties(ignoreUnknown = true)
    record Usage(
            @JsonProperty("prompt_tokens") Long promptTokens,
            @JsonProperty("completion_tokens") Long completionTokens) {}

    /** 제공자 오류 응답 본문 {@code {"error": {...}}}. */
    @JsonIgnoreProperties(ignoreUnknown = true)
    record ErrorBody(@JsonProperty("error") ErrorDetail error) {}

    @JsonIgnoreProperties(ignoreUnknown = true)
    record ErrorDetail(
            @JsonProperty("code") String code,
            @JsonProperty("type") String type) {}
}
