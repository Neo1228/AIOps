package aiops.target.chat.conversation.api;

import aiops.target.chat.conversation.domain.ConversationAttachment;
import com.fasterxml.jackson.annotation.JsonProperty;
import java.time.Instant;
import java.util.UUID;

/** 계약 {@code Attachment}. 본문은 목록 응답에 포함하지 않는다. */
public record AttachmentResponse(
        @JsonProperty("attachment_id") UUID attachmentId,
        @JsonProperty("filename") String filename,
        @JsonProperty("media_type") String mediaType,
        @JsonProperty("content_chars") int contentChars,
        @JsonProperty("created_at") Instant createdAt) {

    public static AttachmentResponse from(ConversationAttachment attachment) {
        return new AttachmentResponse(
                attachment.id().value(),
                attachment.filename(),
                attachment.mediaType(),
                attachment.content().length(),
                attachment.createdAt());
    }
}
