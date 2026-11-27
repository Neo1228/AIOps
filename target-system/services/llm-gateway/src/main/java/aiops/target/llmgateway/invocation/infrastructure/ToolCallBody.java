package aiops.target.llmgateway.invocation.infrastructure;

import com.fasterxml.jackson.annotation.JsonIgnoreProperties;
import com.fasterxml.jackson.annotation.JsonInclude;
import com.fasterxml.jackson.annotation.JsonProperty;

/** Chat Completions 툴 호출 표현. {@code function.arguments}는 JSON 문자열. */
@JsonInclude(JsonInclude.Include.NON_NULL)
@JsonIgnoreProperties(ignoreUnknown = true)
record ToolCallBody(
        @JsonProperty("id") String id,
        @JsonProperty("type") String type,
        @JsonProperty("function") Function function) {

    static final String FUNCTION_TYPE = "function";

    @JsonInclude(JsonInclude.Include.NON_NULL)
    @JsonIgnoreProperties(ignoreUnknown = true)
    record Function(
            @JsonProperty("name") String name,
            @JsonProperty("arguments") String arguments) {}
}
