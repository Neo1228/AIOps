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
            new MessageError(MessageErrorCode.UPSTREAM_TIMEOUT, "upstream request timed out", 504);
    private static final MessageError UNAVAILABLE =
            new MessageError(MessageErrorCode.UPSTREAM_UNAVAILABLE, "upstream service unavailable", 503);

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
    void markOutcomeUnknownRecordsErrorAndCompletionTimeWithoutContent() {
        Message message = Message.startResponse(MessageId.newId(), CONVERSATION, NOW);

        message.markOutcomeUnknown(TIMEOUT, Optional.of(RUN), NOW.plusSeconds(1));

        assertThat(message.status()).isEqualTo(MessageStatus.OUTCOME_UNKNOWN);
        assertThat(message.error()).contains(TIMEOUT);
        assertThat(message.content()).isEmpty();
        assertThat(message.runId()).contains(RUN);
        assertThat(message.completedAt()).contains(NOW.plusSeconds(1));
    }

    @Test
    void completeFromOutcomeUnknownClearsError() {
        Message message = Message.startResponse(MessageId.newId(), CONVERSATION, NOW);
        message.markOutcomeUnknown(TIMEOUT, Optional.empty(), NOW);

        message.complete(RUN, "answer", NOW.plusSeconds(5));

        assertThat(message.status()).isEqualTo(MessageStatus.COMPLETED);
        assertThat(message.error()).isEmpty();
        assertThat(message.content()).contains("answer");
        assertThat(message.runId()).contains(RUN);
        assertThat(message.completedAt()).contains(NOW.plusSeconds(5));
    }

    @Test
    void failFromOutcomeUnknownReplacesErrorAndKeepsRun() {
        Message message = Message.startResponse(MessageId.newId(), CONVERSATION, NOW);
        message.markOutcomeUnknown(TIMEOUT, Optional.of(RUN), NOW);

        message.fail(UNAVAILABLE, Optional.empty(), NOW.plusSeconds(5));

        assertThat(message.status()).isEqualTo(MessageStatus.FAILED);
        assertThat(message.error()).contains(UNAVAILABLE);
        assertThat(message.runId()).contains(RUN);
    }

    @Test
    void terminalOrUserMessageRejectsMarkOutcomeUnknown() {
        Message completed = Message.startResponse(MessageId.newId(), CONVERSATION, NOW);
        completed.complete(RUN, "answer", NOW);
        Message failed = Message.startResponse(MessageId.newId(), CONVERSATION, NOW);
        failed.fail(UNAVAILABLE, Optional.empty(), NOW);
        Message unknown = Message.startResponse(MessageId.newId(), CONVERSATION, NOW);
        unknown.markOutcomeUnknown(TIMEOUT, Optional.empty(), NOW);
        Message user = Message.accept(MessageId.newId(), CONVERSATION, new MessageContent("hi"), NOW);

        for (Message message : new Message[] {completed, failed, unknown, user}) {
            MessageStatus before = message.status();
            assertThatThrownBy(() -> message.markOutcomeUnknown(TIMEOUT, Optional.empty(), NOW))
                    .isInstanceOf(IllegalStatusTransitionException.class);
            assertThat(message.status()).isEqualTo(before);
        }
        assertThatThrownBy(() -> failed.complete(RUN, "answer", NOW))
                .isInstanceOf(IllegalStatusTransitionException.class);
    }

    @Test
    void restoreRejectsOutcomeUnknownWithoutErrorOrCompletionTime() {
        assertThatThrownBy(() -> Message.restore(
                        MessageId.newId(),
                        CONVERSATION,
                        MessageRole.ASSISTANT,
                        MessageStatus.OUTCOME_UNKNOWN,
                        null,
                        null,
                        null,
                        NOW,
                        NOW,
                        0))
                .isInstanceOf(IllegalArgumentException.class);
        assertThatThrownBy(() -> Message.restore(
                        MessageId.newId(),
                        CONVERSATION,
                        MessageRole.ASSISTANT,
                        MessageStatus.OUTCOME_UNKNOWN,
                        null,
                        null,
                        TIMEOUT,
                        NOW,
                        null,
                        0))
                .isInstanceOf(IllegalArgumentException.class);
    }

    @Test
    void messageErrorRejectsNonErrorHttpStatus() {
        assertThatThrownBy(() -> new MessageError(MessageErrorCode.INTERNAL_ERROR, "internal error", 200))
                .isInstanceOf(IllegalArgumentException.class);
        assertThatThrownBy(() -> new MessageError(MessageErrorCode.INTERNAL_ERROR, "internal error", 600))
                .isInstanceOf(IllegalArgumentException.class);
        assertThat(MessageError.of(MessageErrorCode.UPSTREAM_UNAVAILABLE, "unavailable")
                        .httpStatus())
                .isEqualTo(502);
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
