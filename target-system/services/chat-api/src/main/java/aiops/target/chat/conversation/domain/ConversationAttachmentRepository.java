package aiops.target.chat.conversation.domain;

import java.util.List;
import java.util.Optional;

/** 대화 첨부 저장소 포트. */
public interface ConversationAttachmentRepository {

    List<ConversationAttachment> list(ConversationId conversationId);

    Optional<ConversationAttachment> find(ConversationId conversationId, AttachmentId attachmentId);

    boolean add(ConversationAttachment attachment);

    boolean update(ConversationAttachment attachment);

    boolean delete(ConversationId conversationId, AttachmentId attachmentId);

    /** 본문 키워드 검색. 순위 내림차순. */
    List<AttachmentSearchHit> search(ConversationId conversationId, String query, int limit);
}
