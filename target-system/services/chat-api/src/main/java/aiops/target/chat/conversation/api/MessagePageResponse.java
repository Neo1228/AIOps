package aiops.target.chat.conversation.api;

import aiops.target.chat.conversation.domain.MessagePage;
import com.fasterxml.jackson.annotation.JsonProperty;
import java.util.List;

/** 계약 {@code MessagePage}. */
public record MessagePageResponse(
        @JsonProperty("items") List<MessageResponse> items,
        @JsonProperty("next_page_token") String nextPageToken) {

    static MessagePageResponse from(MessagePage page) {
        return new MessagePageResponse(
                page.items().stream().map(MessageResponse::from).toList(),
                page.nextPageToken().orElse(null));
    }
}
