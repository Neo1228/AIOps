package aiops.target.chat.conversation.domain;

/** 첨부 본문 검색 결과. */
public record AttachmentSearchHit(
        AttachmentId attachmentId, String filename, String mediaType, String snippet, double rank) {

    public AttachmentSearchHit {
        if (filename == null || filename.isBlank()) {
            throw new IllegalArgumentException("filename must not be blank");
        }
        if (snippet == null) {
            throw new IllegalArgumentException("snippet must not be null");
        }
    }
}
