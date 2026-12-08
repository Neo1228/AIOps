package aiops.target.chat.conversation.domain;

import aiops.target.shared.kernel.IdempotencyKey;
import java.util.Optional;

/** 대화 저장소 포트. */
public interface ConversationRepository {

    Optional<Conversation> findById(ConversationId id);

    Optional<Conversation> findByIdempotencyKey(IdempotencyKey idempotencyKey);

    /**
     * 새 대화 저장.
     *
     * @return 저장 여부. 같은 멱등 키의 대화 존재 시 false (저장 없음)
     */
    boolean add(Conversation conversation);

    /** 워크스페이스 대화 검색. 제목·메시지 본문 부분 일치, 생성 시각 내림차순. */
    ConversationPage search(
            WorkspaceId workspaceId,
            String query,
            Optional<ConversationPageToken> cursor,
            int limit,
            boolean includeDeleted);

    /** 대화 소프트 삭제. 이미 삭제됐거나 없으면 false. */
    boolean softDelete(ConversationId conversationId);

    /** 삭제된 대화 복구. 삭제 상태가 아니면 false. */
    boolean restore(ConversationId conversationId);
}
