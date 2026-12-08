package aiops.target.toolruntime.mcp.application;

import java.util.List;
import java.util.Map;

/** MCP {@code prompts/list}·{@code prompts/get}. 운영 분석 프롬프트 템플릿을 외부 에이전트에 노출한다. */
public final class McpPromptService {

    private static final List<Map<String, Object>> PROMPTS = List.of(
            Map.of(
                    "name", "analyze-incident",
                    "description", "장애의 관측 근거를 정리하는 분석 프롬프트",
                    "arguments",
                            List.of(
                                    Map.of("name", "incident_id", "description", "Incident ID", "required", true),
                                    Map.of("name", "time_window", "description", "조회 시간 범위", "required", false))),
            Map.of(
                    "name", "explain-error",
                    "description", "오류 코드의 의미와 확인 순서를 설명하는 프롬프트",
                    "arguments", List.of(Map.of("name", "error_code", "description", "오류 코드", "required", true))));

    public List<Map<String, Object>> list() {
        return PROMPTS;
    }

    public Map<String, Object> get(Map<String, Object> params) {
        if (params == null || !(params.get("name") instanceof String name)) {
            throw new McpProtocolException(-32602, "prompts/get.params.name is required");
        }
        @SuppressWarnings("unchecked")
        Map<String, Object> arguments =
                params.get("arguments") instanceof Map<?, ?> map ? (Map<String, Object>) map : Map.of();
        String text = switch (name) {
            case "analyze-incident" -> analyze(arguments);
            case "explain-error" -> explain(arguments);
            default -> throw new McpProtocolException(-32602, "prompt not found: " + name);
        };
        return Map.of(
                "description",
                name,
                "messages",
                List.of(Map.of("role", "user", "content", Map.of("type", "text", "text", text))));
    }

    private static String analyze(Map<String, Object> arguments) {
        String incidentId = required(arguments, "incident_id");
        String window = optional(arguments, "time_window", "최근 30분");
        return "Incident " + incidentId + "의 원인을 분석한다. 조회 범위: " + window
                + ". 로그·메트릭·trace·변경 이력을 근거로 가설과 반박 근거를 함께 정리한다.";
    }

    private static String explain(Map<String, Object> arguments) {
        String errorCode = required(arguments, "error_code");
        return "오류 코드 " + errorCode + "의 의미, 발생 조건, 확인 순서를 설명한다. 근거가 부족하면 부족하다고 명시한다.";
    }

    private static String required(Map<String, Object> arguments, String name) {
        Object value = arguments.get(name);
        if (!(value instanceof String text) || text.isBlank()) {
            throw new McpProtocolException(-32602, "prompts/get argument missing: " + name);
        }
        return text;
    }

    private static String optional(Map<String, Object> arguments, String name, String fallback) {
        Object value = arguments.get(name);
        return value instanceof String text && !text.isBlank() ? text : fallback;
    }
}
