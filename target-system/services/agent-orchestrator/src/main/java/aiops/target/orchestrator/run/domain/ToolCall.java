package aiops.target.orchestrator.run.domain;

import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.Objects;

/**
 * 모델 응답의 툴 호출 요청.
 *
 * @param toolCallId 제공자 툴 호출 ID
 * @param toolName 툴 이름
 * @param arguments 툴 입력 JSON 객체 (값: 문자열·수·불리언·null·중첩 Map·List)
 */
public record ToolCall(String toolCallId, String toolName, Map<String, Object> arguments) {

    public ToolCall {
        Objects.requireNonNull(toolCallId, "toolCallId must not be null");
        Objects.requireNonNull(toolName, "toolName must not be null");
        arguments = Collections.unmodifiableMap(
                new LinkedHashMap<>(Objects.requireNonNull(arguments, "arguments must not be null")));
    }
}
