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
}
