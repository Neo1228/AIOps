package aiops.target.chat.conversation.domain;

import java.time.Instant;
import java.util.Optional;

/** 대화 요약 저장소. 대화당 1건, 마지막 요약 지점을 보관한다. */
public interface ConversationSummaryRepository {

    Optional<ConversationSummaryRecord> find(ConversationId conversationId);

    void save(ConversationSummaryRecord summary);

    /** 지정 시각 이전에 갱신된 요약을 삭제한다. */
    int deleteUpdatedBefore(Instant cutoff);
}
