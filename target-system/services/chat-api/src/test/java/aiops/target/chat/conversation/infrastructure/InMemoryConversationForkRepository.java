package aiops.target.chat.conversation.infrastructure;

import aiops.target.chat.conversation.domain.ConversationFork;
import aiops.target.chat.conversation.domain.ConversationForkRepository;
import aiops.target.chat.conversation.domain.ConversationId;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.concurrent.ConcurrentHashMap;

/** 분기 계보 테스트 대역. */
public class InMemoryConversationForkRepository implements ConversationForkRepository {

    private final Map<ConversationId, ConversationFork> byChild = new ConcurrentHashMap<>();

    @Override
    public Optional<ConversationFork> find(ConversationId childConversationId) {
        return Optional.ofNullable(byChild.get(childConversationId));
    }

    @Override
    public List<ConversationFork> children(ConversationId parentConversationId) {
        return byChild.values().stream()
                .filter(fork -> fork.parentConversationId().equals(parentConversationId))
                .sorted(java.util.Comparator.comparing(ConversationFork::createdAt))
                .toList();
    }

    @Override
    public void save(ConversationFork fork) {
        byChild.put(fork.childConversationId(), fork);
    }
}
