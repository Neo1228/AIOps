package aiops.target.chat.conversation.infrastructure;

import aiops.target.chat.conversation.domain.Conversation;
import aiops.target.chat.conversation.domain.ConversationId;
import aiops.target.chat.conversation.domain.ConversationRepository;
import aiops.target.chat.conversation.domain.IdempotencyKey;
import java.util.Map;
import java.util.Optional;
import java.util.concurrent.ConcurrentHashMap;

/** 테스트 대역 대화 저장소 (메모리). 멱등 키 unique 제약 재현. */
public final class InMemoryConversationRepository implements ConversationRepository {

    private final Map<ConversationId, Conversation> byId = new ConcurrentHashMap<>();
    private final Map<IdempotencyKey, Conversation> byKey = new ConcurrentHashMap<>();

    @Override
    public Optional<Conversation> findById(ConversationId id) {
        return Optional.ofNullable(byId.get(id));
    }

    @Override
    public Optional<Conversation> findByIdempotencyKey(IdempotencyKey idempotencyKey) {
        return Optional.ofNullable(byKey.get(idempotencyKey));
    }

    @Override
    public synchronized boolean add(Conversation conversation) {
        if (byKey.putIfAbsent(conversation.idempotencyKey(), conversation) != null) {
            return false;
        }
        byId.put(conversation.id(), conversation);
        return true;
    }
}
