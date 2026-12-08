package aiops.target.chat.conversation.api;

import aiops.target.chat.conversation.domain.AttachmentSearchHit;
import com.fasterxml.jackson.annotation.JsonProperty;
import java.util.List;
import java.util.UUID;

/** 계약 {@code AttachmentSearch}. */
public record AttachmentSearchResponse(
        @JsonProperty("items") List<Hit> items) {

    public record Hit(
            @JsonProperty("attachment_id") UUID attachmentId,
            @JsonProperty("filename") String filename,
            @JsonProperty("media_type") String mediaType,
            @JsonProperty("snippet") String snippet,
            @JsonProperty("rank") double rank) {}

    public static AttachmentSearchResponse from(List<AttachmentSearchHit> hits) {
        return new AttachmentSearchResponse(hits.stream()
                .map(hit ->
                        new Hit(hit.attachmentId().value(), hit.filename(), hit.mediaType(), hit.snippet(), hit.rank()))
                .toList());
    }
}
