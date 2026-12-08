package aiops.target.chat.conversation.api;

import aiops.target.chat.conversation.domain.Conversation;
import com.fasterxml.jackson.annotation.JsonProperty;
import java.util.List;

/** 계약 {@code ConversationList}. */
public record ConversationListResponse(
        @JsonProperty("items") List<ConversationResponse> items) {

    static ConversationListResponse from(List<Conversation> conversations) {
        return new ConversationListResponse(
                conversations.stream().map(ConversationResponse::from).toList());
    }
}
