package aiops.target.llmgateway.invocation.domain;

import java.util.Map;
import java.util.Objects;

/**
 * 모델의 툴 호출 요청 하나.
 *
 * @param toolCallId 제공자가 발급한 툴 호출 ID
 * @param toolName 툴 이름
 * @param arguments 툴 입력 (JSON 객체)
 */
public record ToolCall(String toolCallId, String toolName, Map<String, Object> arguments) {

    public ToolCall {
        Objects.requireNonNull(toolCallId, "toolCallId must not be null");
        Objects.requireNonNull(toolName, "toolName must not be null");
        Objects.requireNonNull(arguments, "arguments must not be null");
    }
}
