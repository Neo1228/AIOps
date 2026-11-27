package aiops.target.chat.conversation.domain;

import aiops.target.shared.kernel.IdempotencyKey;
import java.time.Instant;
import java.util.Objects;
import java.util.Optional;

/** 사용자와 어시스턴트 간 메시지 묶음. 워크스페이스와 응답 에이전트 고정. 상태 없음. */
public record Conversation(
        ConversationId id,
        WorkspaceId workspaceId,
        AgentId agentId,
        Optional<String> title,
        IdempotencyKey idempotencyKey,
        Instant createdAt) {

    public static final int TITLE_MAX_LENGTH = 200;

    public Conversation {
        Objects.requireNonNull(id, "id must not be null");
        Objects.requireNonNull(workspaceId, "workspaceId must not be null");
        Objects.requireNonNull(agentId, "agentId must not be null");
        Objects.requireNonNull(title, "title must not be null");
        Objects.requireNonNull(idempotencyKey, "idempotencyKey must not be null");
        Objects.requireNonNull(createdAt, "createdAt must not be null");
        if (title.isPresent() && title.get().length() > TITLE_MAX_LENGTH) {
            throw new IllegalArgumentException("title must be at most " + TITLE_MAX_LENGTH + " chars");
        }
    }

    /** 멱등 재요청 판정: 같은 워크스페이스·에이전트·제목 여부. */
    public boolean matchesRequest(WorkspaceId workspaceId, AgentId agentId, Optional<String> title) {
        return this.workspaceId.equals(workspaceId) && this.agentId.equals(agentId) && this.title.equals(title);
    }
}
