package aiops.target.chat.conversation.domain;

/** 첨부 입력 오류. HTTP 422 INVALID_ATTACHMENT. */
public class InvalidAttachmentException extends RuntimeException {

    private static final long serialVersionUID = 1L;

    public InvalidAttachmentException(String message) {
        super(message);
    }
}
