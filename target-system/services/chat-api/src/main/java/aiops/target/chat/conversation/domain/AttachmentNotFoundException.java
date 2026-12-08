package aiops.target.chat.conversation.domain;

/** 대화에 없는 첨부. HTTP 404 ATTACHMENT_NOT_FOUND. */
public class AttachmentNotFoundException extends RuntimeException {

    private static final long serialVersionUID = 1L;

    public AttachmentNotFoundException(AttachmentId id) {
        super("attachment not found: " + id);
    }
}
