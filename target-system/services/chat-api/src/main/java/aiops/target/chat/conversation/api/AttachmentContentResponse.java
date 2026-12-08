package aiops.target.chat.conversation.api;

import aiops.target.chat.conversation.domain.ConversationAttachment;
import com.fasterxml.jackson.annotation.JsonProperty;
import java.time.Instant;
import java.util.UUID;

/** 계약 {@code AttachmentContent}. 본문 포함 조회. */
public record AttachmentContentResponse(
        @JsonProperty("attachment_id") UUID attachmentId,
        @JsonProperty("filename") String filename,
        @JsonProperty("media_type") String mediaType,
        @JsonProperty("content") String content,
        @JsonProperty("created_at") Instant createdAt) {

    public static AttachmentContentResponse from(ConversationAttachment attachment) {
        return new AttachmentContentResponse(
                attachment.id().value(),
                attachment.filename(),
                attachment.mediaType(),
                attachment.content(),
                attachment.createdAt());
    }
}
