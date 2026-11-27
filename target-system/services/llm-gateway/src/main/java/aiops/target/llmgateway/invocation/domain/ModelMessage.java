package aiops.target.llmgateway.invocation.domain;

import java.util.List;
import java.util.Objects;

/**
 * 모델 입력 메시지 하나.
 *
 * @param role 역할
 * @param content 본문. role=ASSISTANT이고 툴 호출이 있으면 null 허용
 * @param toolCallId role=TOOL의 대상 툴 호출 ID. 그 밖에는 null
 * @param toolCalls role=ASSISTANT의 툴 호출 목록. 없으면 빈 목록
 */
public record ModelMessage(ModelMessageRole role, String content, String toolCallId, List<ToolCall> toolCalls) {

    public ModelMessage {
        Objects.requireNonNull(role, "role must not be null");
        toolCalls = toolCalls == null ? List.of() : List.copyOf(toolCalls);
    }
}
