package aiops.target.chat.conversation.infrastructure;

import aiops.target.chat.conversation.domain.Conversation;
import aiops.target.chat.conversation.domain.ConversationId;
import aiops.target.chat.conversation.domain.ConversationPage;
import aiops.target.chat.conversation.domain.ConversationPageToken;
import aiops.target.chat.conversation.domain.ConversationRepository;
import aiops.target.chat.conversation.domain.WorkspaceId;
import aiops.target.shared.kernel.IdempotencyKey;
import java.util.Comparator;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.Set;
import java.util.concurrent.ConcurrentHashMap;

/** 테스트 대역 대화 저장소 (메모리). 멱등 키 unique 제약 재현. */
public final class InMemoryConversationRepository implements ConversationRepository {

    private final Map<ConversationId, Conversation> byId = new ConcurrentHashMap<>();
    private final Map<IdempotencyKey, Conversation> byKey = new ConcurrentHashMap<>();
    private final Set<ConversationId> deleted = ConcurrentHashMap.newKeySet();

    @Override
    public Optional<Conversation> findById(ConversationId id) {
        return deleted.contains(id) ? Optional.empty() : Optional.ofNullable(byId.get(id));
    }

    @Override
    public Optional<Conversation> findByIdempotencyKey(IdempotencyKey idempotencyKey) {
        Conversation conversation = byKey.get(idempotencyKey);
        return conversation == null || deleted.contains(conversation.id())
                ? Optional.empty()
                : Optional.of(conversation);
    }

    @Override
    public ConversationPage search(
            WorkspaceId workspaceId,
            String query,
            Optional<ConversationPageToken> cursor,
            int limit,
            boolean includeDeleted) {
        List<Conversation> matches = byId.values().stream()
                .filter(conversation -> includeDeleted || !deleted.contains(conversation.id()))
                .filter(conversation -> conversation.workspaceId().equals(workspaceId))
                .filter(conversation -> query == null
                        || query.isBlank()
                        || conversation.title().orElse("").toLowerCase().contains(query.toLowerCase()))
                .filter(conversation -> cursor.isEmpty()
                        || conversation.createdAt().isBefore(cursor.get().createdAt())
                        || (conversation.createdAt().equals(cursor.get().createdAt())
                                && conversation
                                                .id()
                                                .value()
                                                .compareTo(cursor.get()
                                                        .conversationId()
                                                        .value())
                                        < 0))
                .sorted(Comparator.comparing(Conversation::createdAt)
                        .thenComparing(conversation -> conversation.id().value())
                        .reversed())
                .toList();
        List<Conversation> page = matches.subList(0, Math.min(limit, matches.size()));
        Optional<String> next = matches.size() > limit
                ? Optional.of(new ConversationPageToken(
                                page.getLast().createdAt(), page.getLast().id())
                        .encode())
                : Optional.empty();
        return new ConversationPage(page, next);
    }

    @Override
    public boolean softDelete(ConversationId conversationId) {
        return byId.containsKey(conversationId) && deleted.add(conversationId);
    }

    @Override
    public boolean restore(ConversationId conversationId) {
        return deleted.remove(conversationId);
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
