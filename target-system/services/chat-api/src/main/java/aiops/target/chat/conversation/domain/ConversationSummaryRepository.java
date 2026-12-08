package aiops.target.chat.conversation.domain;

import java.util.Optional;

/** 대화 요약 저장소. 대화당 1건, 마지막 요약 지점을 보관한다. */
public interface ConversationSummaryRepository {

    Optional<ConversationSummaryRecord> find(ConversationId conversationId);

    void save(ConversationSummaryRecord summary);
}
