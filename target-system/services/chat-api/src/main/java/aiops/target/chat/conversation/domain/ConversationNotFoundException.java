package aiops.target.chat.conversation.domain;

import java.io.Serial;

/** 대화 부재. 정책 거절(CONVERSATION_NOT_FOUND). */
public final class ConversationNotFoundException extends RuntimeException {

    @Serial
    private static final long serialVersionUID = 1L;

    private final transient ConversationId conversationId;

    public ConversationNotFoundException(ConversationId conversationId) {
        super("conversation not found: " + conversationId);
        this.conversationId = conversationId;
    }

    public ConversationId conversationId() {
        return conversationId;
    }
}
