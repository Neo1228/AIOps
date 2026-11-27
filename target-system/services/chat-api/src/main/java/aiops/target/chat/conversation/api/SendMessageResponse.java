package aiops.target.chat.conversation.api;

import aiops.target.chat.conversation.domain.MessageExchange;
import com.fasterxml.jackson.annotation.JsonProperty;

/** 계약 {@code SendMessageResponse}. */
public record SendMessageResponse(
        @JsonProperty("user_message") MessageResponse userMessage,
        @JsonProperty("assistant_message") MessageResponse assistantMessage) {

    static SendMessageResponse from(MessageExchange exchange) {
        return new SendMessageResponse(
                MessageResponse.from(exchange.userMessage()), MessageResponse.from(exchange.assistantMessage()));
    }
}
