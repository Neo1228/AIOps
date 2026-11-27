package aiops.target.chat.conversation.domain;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import aiops.target.shared.kernel.IdempotencyKey;
import java.time.Instant;
import java.util.List;
import java.util.Optional;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.NullSource;
import org.junit.jupiter.params.provider.ValueSource;

class ValueObjectsTests {

    private static final Instant NOW = Instant.parse("2026-11-27T10:00:00Z");

    @ParameterizedTest
    @NullSource
    @ValueSource(strings = {"", " ", "\n\t"})
    void messageContentRejectsEmptyOrBlank(String value) {
        assertThatThrownBy(() -> new MessageContent(value))
                .isInstanceOf(InvalidMessageException.class)
                .hasMessage("message content is empty");
    }

    @Test
    void messageContentAcceptsUpToMaxLength() {
        assertThat(new MessageContent("a".repeat(MessageContent.MAX_LENGTH)).value())
                .hasSize(MessageContent.MAX_LENGTH);
        assertThatThrownBy(() -> new MessageContent("a".repeat(MessageContent.MAX_LENGTH + 1)))
                .isInstanceOf(InvalidMessageException.class)
                .hasMessage("message content exceeds 8000 chars");
    }

    @Test
    void idempotencyKeyRequiresOneTo128NonBlankChars() {
        assertThat(new IdempotencyKey("k".repeat(128)).value()).hasSize(128);
        assertThatThrownBy(() -> new IdempotencyKey(" ")).isInstanceOf(IllegalArgumentException.class);
        assertThatThrownBy(() -> new IdempotencyKey("k".repeat(129))).isInstanceOf(IllegalArgumentException.class);
    }

    @Test
    void conversationMatchesOnlySameRequestBody() {
        WorkspaceId workspace = WorkspaceId.newId();
        AgentId agent = AgentId.newId();
        Conversation conversation = new Conversation(
                ConversationId.newId(), workspace, agent, Optional.of("t"), new IdempotencyKey("k"), NOW);

        assertThat(conversation.matchesRequest(workspace, agent, Optional.of("t")))
                .isTrue();
        assertThat(conversation.matchesRequest(workspace, agent, Optional.empty()))
                .isFalse();
        assertThat(conversation.matchesRequest(workspace, AgentId.newId(), Optional.of("t")))
                .isFalse();
    }

    @Test
    void exchangeMatchesOnlySameUserContent() {
        ConversationId conversation = ConversationId.newId();
        MessageExchange exchange = new MessageExchange(
                new IdempotencyKey("k"),
                Message.accept(MessageId.newId(), conversation, new MessageContent("hi"), NOW),
                Message.startResponse(MessageId.newId(), conversation, NOW));

        assertThat(exchange.matchesRequest(new MessageContent("hi"))).isTrue();
        assertThat(exchange.matchesRequest(new MessageContent("hi!"))).isFalse();
    }

    @Test
    void agentRunRequestRequiresUserMessageLast() {
        List<InputMessage> endsWithAssistant =
                List.of(new InputMessage(MessageRole.USER, "q"), new InputMessage(MessageRole.ASSISTANT, "a"));

        assertThatThrownBy(() -> new AgentRunRequest(
                        WorkspaceId.newId(),
                        AgentId.newId(),
                        ConversationId.newId(),
                        MessageId.newId(),
                        endsWithAssistant))
                .isInstanceOf(IllegalArgumentException.class);
    }

    @Test
    void failureKindsMapToEdgeErrorCodes() {
        assertThat(DownstreamFailure.TIMED_OUT.errorCode()).isEqualTo(MessageErrorCode.UPSTREAM_TIMEOUT);
        assertThat(DownstreamFailure.UNAVAILABLE.errorCode()).isEqualTo(MessageErrorCode.UPSTREAM_UNAVAILABLE);
        assertThat(DownstreamFailure.ERROR_RESPONSE.errorCode()).isEqualTo(MessageErrorCode.UPSTREAM_UNAVAILABLE);
        assertThat(DownstreamFailure.TIMED_OUT.httpStatus()).isEqualTo(504);
        assertThat(DownstreamFailure.UNAVAILABLE.httpStatus()).isEqualTo(503);
        assertThat(DownstreamFailure.ERROR_RESPONSE.httpStatus()).isEqualTo(502);
        assertThat(AgentRunRejection.QUOTA_EXCEEDED.errorCode()).isEqualTo(MessageErrorCode.QUOTA_EXCEEDED);
        assertThat(AgentRunRejection.AGENT_NOT_FOUND.errorCode()).isEqualTo(MessageErrorCode.AGENT_NOT_FOUND);
    }
}
