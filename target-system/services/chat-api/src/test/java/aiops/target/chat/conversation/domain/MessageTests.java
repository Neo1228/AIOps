package aiops.target.chat.conversation.domain;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import aiops.target.shared.kernel.IllegalStatusTransitionException;
import java.time.Instant;
import java.util.Optional;
import org.junit.jupiter.api.Test;

class MessageTests {

    private static final Instant NOW = Instant.parse("2026-11-27T10:00:00Z");
    private static final ConversationId CONVERSATION = ConversationId.newId();
    private static final AgentRunId RUN = AgentRunId.newId();
    private static final MessageError TIMEOUT =
            new MessageError(MessageErrorCode.UPSTREAM_TIMEOUT, "upstream request timed out");

    @Test
    void acceptedUserMessageKeepsContent() {
        Message message = Message.accept(MessageId.newId(), CONVERSATION, new MessageContent("hi"), NOW);

        assertThat(message.role()).isEqualTo(MessageRole.USER);
        assertThat(message.status()).isEqualTo(MessageStatus.ACCEPTED);
        assertThat(message.content()).contains("hi");
        assertThat(message.completedAt()).isEmpty();
    }

    @Test
    void assistantResponseStartsInProgressWithoutContent() {
        Message message = Message.startResponse(MessageId.newId(), CONVERSATION, NOW);

        assertThat(message.role()).isEqualTo(MessageRole.ASSISTANT);
        assertThat(message.status()).isEqualTo(MessageStatus.IN_PROGRESS);
        assertThat(message.content()).isEmpty();
        assertThat(message.runId()).isEmpty();
    }

    @Test
    void completeRecordsRunAndContent() {
        Message message = Message.startResponse(MessageId.newId(), CONVERSATION, NOW);

        message.complete(RUN, "answer", NOW.plusSeconds(1));

        assertThat(message.status()).isEqualTo(MessageStatus.COMPLETED);
        assertThat(message.content()).contains("answer");
        assertThat(message.runId()).contains(RUN);
        assertThat(message.completedAt()).contains(NOW.plusSeconds(1));
        assertThat(message.error()).isEmpty();
    }

    @Test
    void failRecordsErrorWithoutContent() {
        Message message = Message.startResponse(MessageId.newId(), CONVERSATION, NOW);

        message.fail(TIMEOUT, Optional.empty(), NOW.plusSeconds(1));

        assertThat(message.status()).isEqualTo(MessageStatus.FAILED);
        assertThat(message.error()).contains(TIMEOUT);
        assertThat(message.content()).isEmpty();
        assertThat(message.runId()).isEmpty();
        assertThat(message.completedAt()).contains(NOW.plusSeconds(1));
    }

    @Test
    void terminalAssistantMessageRejectsFurtherTransition() {
        Message message = Message.startResponse(MessageId.newId(), CONVERSATION, NOW);
        message.complete(RUN, "answer", NOW);

        assertThatThrownBy(() -> message.fail(TIMEOUT, Optional.of(RUN), NOW))
                .isInstanceOf(IllegalStatusTransitionException.class);
        assertThat(message.status()).isEqualTo(MessageStatus.COMPLETED);
    }

    @Test
    void userMessageCannotBeCompleted() {
        Message message = Message.accept(MessageId.newId(), CONVERSATION, new MessageContent("hi"), NOW);

        assertThatThrownBy(() -> message.complete(RUN, "answer", NOW))
                .isInstanceOf(IllegalStatusTransitionException.class);
    }

    @Test
    void restoreRejectsInconsistentState() {
        assertThatThrownBy(() -> Message.restore(
                        MessageId.newId(),
                        CONVERSATION,
                        MessageRole.ASSISTANT,
                        MessageStatus.COMPLETED,
                        null,
                        RUN,
                        null,
                        NOW,
                        NOW,
                        0))
                .isInstanceOf(IllegalArgumentException.class);
        assertThatThrownBy(() -> Message.restore(
                        MessageId.newId(),
                        CONVERSATION,
                        MessageRole.USER,
                        MessageStatus.IN_PROGRESS,
                        null,
                        null,
                        null,
                        NOW,
                        null,
                        0))
                .isInstanceOf(IllegalArgumentException.class);
    }
}
