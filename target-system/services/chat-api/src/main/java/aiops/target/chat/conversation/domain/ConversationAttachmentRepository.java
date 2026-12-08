package aiops.target.chat.conversation.domain;

import java.util.List;

/** 대화 첨부 저장소 포트. */
public interface ConversationAttachmentRepository {

    List<ConversationAttachment> list(ConversationId conversationId);

    boolean add(ConversationAttachment attachment);

    boolean delete(ConversationId conversationId, AttachmentId attachmentId);
}
