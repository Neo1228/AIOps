package aiops.target.chat.conversation.infrastructure;

import aiops.target.chat.conversation.domain.ConversationId;
import aiops.target.chat.conversation.domain.ConversationSummaryRecord;
import aiops.target.chat.conversation.domain.ConversationSummaryRepository;
import java.time.Instant;
import java.util.Map;
import java.util.Optional;
import java.util.concurrent.ConcurrentHashMap;

/** 요약 저장소 테스트 대역. */
public class InMemoryConversationSummaryRepository implements ConversationSummaryRepository {

    private final Map<ConversationId, ConversationSummaryRecord> summaries = new ConcurrentHashMap<>();

    @Override
    public Optional<ConversationSummaryRecord> find(ConversationId conversationId) {
        return Optional.ofNullable(summaries.get(conversationId));
    }

    @Override
    public void save(ConversationSummaryRecord summary) {
        summaries.put(summary.conversationId(), summary);
    }

    @Override
    public int deleteUpdatedBefore(Instant cutoff) {
        int before = summaries.size();
        summaries.entrySet().removeIf(entry -> entry.getValue().updatedAt().isBefore(cutoff));
        return before - summaries.size();
    }
}
