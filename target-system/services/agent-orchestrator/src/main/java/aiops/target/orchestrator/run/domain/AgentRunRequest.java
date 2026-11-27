package aiops.target.orchestrator.run.domain;

import aiops.target.orchestrator.agent.domain.AgentId;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.HexFormat;
import java.util.List;
import java.util.Objects;

/**
 * Run 생성 요청 본문. 멱등 판정 대상.
 *
 * @param workspaceId 워크스페이스
 * @param agentId 실행할 에이전트 정의
 * @param conversationId 대화
 * @param messageId Run을 시작한 사용자 메시지
 * @param inputMessages 대화 맥락. 마지막 항목이 이번 사용자 메시지
 */
public record AgentRunRequest(
        WorkspaceId workspaceId,
        AgentId agentId,
        ConversationId conversationId,
        MessageId messageId,
        List<InputMessage> inputMessages) {

    public AgentRunRequest {
        Objects.requireNonNull(workspaceId, "workspaceId must not be null");
        Objects.requireNonNull(agentId, "agentId must not be null");
        Objects.requireNonNull(conversationId, "conversationId must not be null");
        Objects.requireNonNull(messageId, "messageId must not be null");
        inputMessages = List.copyOf(Objects.requireNonNull(inputMessages, "inputMessages must not be null"));
        if (inputMessages.isEmpty()) {
            throw new IllegalArgumentException("inputMessages must not be empty");
        }
    }

    /**
     * 요청 본문 지문: 필드별 길이 접두 직렬화의 SHA-256 16진 문자열. 같은 멱등 키의 본문 동일성 판정용, 본문 원문 미저장.
     */
    public String fingerprint() {
        StringBuilder canonical = new StringBuilder();
        append(canonical, workspaceId.toString());
        append(canonical, agentId.toString());
        append(canonical, conversationId.toString());
        append(canonical, messageId.toString());
        for (InputMessage message : inputMessages) {
            append(canonical, message.role().name());
            append(canonical, message.content());
        }
        try {
            byte[] digest = MessageDigest.getInstance("SHA-256")
                    .digest(canonical.toString().getBytes(StandardCharsets.UTF_8));
            return HexFormat.of().formatHex(digest);
        } catch (NoSuchAlgorithmException e) {
            throw new IllegalStateException("SHA-256 not available", e);
        }
    }

    private static void append(StringBuilder canonical, String value) {
        canonical.append(value.length()).append(':').append(value).append(';');
    }
}
