package aiops.target.chat.conversation.domain;

import java.util.List;
import java.util.Optional;

/** 대화 분기 계보 저장소. */
public interface ConversationForkRepository {

    Optional<ConversationFork> find(ConversationId childConversationId);

    List<ConversationFork> children(ConversationId parentConversationId);

    void save(ConversationFork fork);
}
