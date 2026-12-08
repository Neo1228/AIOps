package aiops.target.chat.conversation.application;

import com.fasterxml.jackson.annotation.JsonProperty;
import jakarta.validation.constraints.NotNull;
import java.util.UUID;

/** 대화 분기 요청: 지정 메시지까지 새 대화로 복제한다. */
public record ForkConversationRequest(
        @JsonProperty("through_message_id") @NotNull UUID throughMessageId) {}
