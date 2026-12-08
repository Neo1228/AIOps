package aiops.target.chat.conversation.domain;

/** 대화당 첨부 상한 초과. HTTP 409 ATTACHMENT_LIMIT_EXCEEDED. */
public class AttachmentLimitExceededException extends RuntimeException {

    private static final long serialVersionUID = 1L;

    public AttachmentLimitExceededException(int max) {
        super("attachment limit exceeded: at most " + max + " per conversation");
    }
}
