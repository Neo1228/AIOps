package aiops.target.chat.conversation.api;

import aiops.target.chat.conversation.domain.ConversationPage;
import com.fasterxml.jackson.annotation.JsonProperty;
import java.util.List;

/** 계약 {@code ConversationList}. */
public record ConversationListResponse(
        @JsonProperty("items") List<ConversationResponse> items,
        @JsonProperty("next_page_token") String nextPageToken) {

    static ConversationListResponse from(ConversationPage page) {
        return new ConversationListResponse(
                page.items().stream().map(ConversationResponse::from).toList(),
                page.nextPageToken().orElse(null));
    }
}
