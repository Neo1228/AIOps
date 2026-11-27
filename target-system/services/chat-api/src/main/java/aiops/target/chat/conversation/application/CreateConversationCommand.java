package aiops.target.chat.conversation.application;

import aiops.target.chat.conversation.domain.AgentId;
import aiops.target.chat.conversation.domain.IdempotencyKey;
import aiops.target.chat.conversation.domain.WorkspaceId;
import java.util.Objects;
import java.util.Optional;

/** 대화 생성 요청. 멱등 판정 대상 본문: workspaceId, agentId, title. */
public record CreateConversationCommand(
        WorkspaceId workspaceId, AgentId agentId, Optional<String> title, IdempotencyKey idempotencyKey) {

    public CreateConversationCommand {
        Objects.requireNonNull(workspaceId, "workspaceId must not be null");
        Objects.requireNonNull(agentId, "agentId must not be null");
        Objects.requireNonNull(title, "title must not be null");
        Objects.requireNonNull(idempotencyKey, "idempotencyKey must not be null");
    }
}
