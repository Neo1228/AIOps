package aiops.target.chat.conversation.domain;

import java.util.List;
import java.util.Objects;

/**
 * Agent Run 생성 요청 (계약 agent-orchestrator {@code CreateAgentRunRequest}). 멱등 키는 messageId.
 *
 * @param messageId Run을 시작한 사용자 메시지
 * @param inputMessages 대화 맥락. 1~{@value #MAX_INPUT_MESSAGES}건, 마지막 항목이 이번 사용자 메시지
 */
public record AgentRunRequest(
        WorkspaceId workspaceId,
        AgentId agentId,
        ConversationId conversationId,
        MessageId messageId,
        List<InputMessage> inputMessages) {

    public static final int MAX_INPUT_MESSAGES = 100;
    /** 입력 맥락 문자 예산(대략 4자/토큰). 오래된 메시지부터 제외한다. */
    public static final int MAX_INPUT_CHARS = 32_000;

    public AgentRunRequest {
        Objects.requireNonNull(workspaceId, "workspaceId must not be null");
        Objects.requireNonNull(agentId, "agentId must not be null");
        Objects.requireNonNull(conversationId, "conversationId must not be null");
        Objects.requireNonNull(messageId, "messageId must not be null");
        inputMessages = List.copyOf(Objects.requireNonNull(inputMessages, "inputMessages must not be null"));
        if (inputMessages.isEmpty() || inputMessages.size() > MAX_INPUT_MESSAGES) {
            throw new IllegalArgumentException("inputMessages must have 1.." + MAX_INPUT_MESSAGES + " items");
        }
        if (inputMessages.getLast().role() != MessageRole.USER) {
            throw new IllegalArgumentException("last input message must be the user message");
        }
    }
}
