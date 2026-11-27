package aiops.target.orchestrator.run.domain;

import java.util.List;
import java.util.Objects;

/**
 * 모델 호출 메시지 하나.
 *
 * @param role 역할
 * @param content 본문. ASSISTANT 툴 호출 메시지는 null
 * @param toolCallId role=TOOL 전용
 * @param toolCalls role=ASSISTANT 전용 툴 호출 목록
 */
public record ModelMessage(ModelMessageRole role, String content, String toolCallId, List<ToolCall> toolCalls) {

    public ModelMessage {
        Objects.requireNonNull(role, "role must not be null");
        toolCalls = toolCalls == null ? List.of() : List.copyOf(toolCalls);
        if (role == ModelMessageRole.TOOL && toolCallId == null) {
            throw new IllegalArgumentException("TOOL message requires toolCallId");
        }
    }

    public static ModelMessage system(String content) {
        return new ModelMessage(ModelMessageRole.SYSTEM, content, null, null);
    }

    public static ModelMessage of(InputMessage message) {
        ModelMessageRole role = message.role() == MessageRole.USER ? ModelMessageRole.USER : ModelMessageRole.ASSISTANT;
        return new ModelMessage(role, message.content(), null, null);
    }

    public static ModelMessage assistantToolCalls(List<ToolCall> toolCalls) {
        return new ModelMessage(ModelMessageRole.ASSISTANT, null, null, toolCalls);
    }

    public static ModelMessage toolResult(String toolCallId, String content) {
        return new ModelMessage(ModelMessageRole.TOOL, content, toolCallId, null);
    }
}
