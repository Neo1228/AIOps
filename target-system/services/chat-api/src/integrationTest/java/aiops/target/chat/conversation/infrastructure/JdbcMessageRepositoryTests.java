package aiops.target.chat.conversation.infrastructure;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import aiops.target.chat.ChatDatabaseTest;
import aiops.target.chat.TestConversations;
import aiops.target.chat.conversation.domain.AgentRunId;
import aiops.target.chat.conversation.domain.Conversation;
import aiops.target.chat.conversation.domain.InvalidPageTokenException;
import aiops.target.chat.conversation.domain.Message;
import aiops.target.chat.conversation.domain.MessageContent;
import aiops.target.chat.conversation.domain.MessageError;
import aiops.target.chat.conversation.domain.MessageErrorCode;
import aiops.target.chat.conversation.domain.MessageExchange;
import aiops.target.chat.conversation.domain.MessageId;
import aiops.target.chat.conversation.domain.MessagePage;
import aiops.target.chat.conversation.domain.MessageStatus;
import aiops.target.shared.kernel.IdempotencyKey;
import java.time.Instant;
import java.util.ArrayList;
import java.util.List;
import java.util.Optional;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.dao.DataIntegrityViolationException;
import org.springframework.jdbc.core.simple.JdbcClient;

@ChatDatabaseTest
class JdbcMessageRepositoryTests {

    private static final Instant NOW = Instant.parse("2026-11-27T10:00:00.123456Z");

    @Autowired
    JdbcMessageRepository repository;

    @Autowired
    JdbcConversationRepository conversationRepository;

    @Autowired
    JdbcClient jdbcClient;

    TestConversations conversations;
    Conversation conversation;

    @BeforeEach
    void setUp() {
        conversations = new TestConversations(conversationRepository, jdbcClient);
        conversation = conversations.create(NOW);
    }

    @AfterEach
    void tearDown() {
        conversations.deleteAll();
    }

    private MessageExchange exchange(String key, String content, Instant now) {
        return new MessageExchange(
                new IdempotencyKey(key),
                Message.accept(MessageId.newId(), conversation.id(), new MessageContent(content), now),
                Message.startResponse(MessageId.newId(), conversation.id(), now));
    }

    @Test
    void addExchangeStoresBothMessagesAndCreationHistory() {
        MessageExchange exchange = exchange("k1", "hello", NOW);

        assertThat(repository.addExchange(exchange, "sendMessage")).isTrue();

        MessageExchange found = repository
                .findExchange(conversation.id(), new IdempotencyKey("k1"))
                .orElseThrow();
        assertThat(found.userMessage().id()).isEqualTo(exchange.userMessage().id());
        assertThat(found.userMessage().content()).contains("hello");
        assertThat(found.userMessage().status()).isEqualTo(MessageStatus.ACCEPTED);
        assertThat(found.userMessage().createdAt()).isEqualTo(NOW);
        assertThat(found.assistantMessage().id())
                .isEqualTo(exchange.assistantMessage().id());
        assertThat(found.assistantMessage().status()).isEqualTo(MessageStatus.IN_PROGRESS);
        assertThat(history(exchange.assistantMessage().id())).containsExactly("null>IN_PROGRESS:sendMessage");
        assertThat(history(exchange.userMessage().id())).containsExactly("null>ACCEPTED:sendMessage");
    }

    @Test
    void addExchangeReturnsFalseForDuplicateKeyInSameConversation() {
        repository.addExchange(exchange("k1", "hello", NOW), "sendMessage");
        MessageExchange duplicate = exchange("k1", "other", NOW);

        assertThat(repository.addExchange(duplicate, "sendMessage")).isFalse();
        assertThat(repository
                        .findExchange(conversation.id(), new IdempotencyKey("k1"))
                        .orElseThrow()
                        .userMessage()
                        .content())
                .contains("hello");
    }

    @Test
    void sameKeyInAnotherConversationIsIndependent() {
        Conversation other = conversations.create(NOW);
        repository.addExchange(exchange("k1", "hello", NOW), "sendMessage");

        assertThat(repository.findExchange(other.id(), new IdempotencyKey("k1")))
                .isEmpty();
    }

    @Test
    void updateAppliesTransitionOnceAndRecordsHistory() {
        MessageExchange exchange = exchange("k1", "hello", NOW);
        repository.addExchange(exchange, "sendMessage");
        AgentRunId run = AgentRunId.newId();
        Message assistant = exchange.assistantMessage();
        assistant.complete(run, "answer", NOW.plusSeconds(1));

        assertThat(repository.update(assistant, MessageStatus.IN_PROGRESS, "sendMessage"))
                .isTrue();
        assertThat(repository.update(assistant, MessageStatus.IN_PROGRESS, "sendMessage"))
                .isFalse();

        Message stored = repository
                .findExchange(conversation.id(), new IdempotencyKey("k1"))
                .orElseThrow()
                .assistantMessage();
        assertThat(stored.status()).isEqualTo(MessageStatus.COMPLETED);
        assertThat(stored.content()).contains("answer");
        assertThat(stored.runId()).contains(run);
        assertThat(stored.completedAt()).contains(NOW.plusSeconds(1));
        assertThat(stored.version()).isEqualTo(1);
        assertThat(history(assistant.id()))
                .containsExactly("null>IN_PROGRESS:sendMessage", "IN_PROGRESS>COMPLETED:sendMessage");
    }

    @Test
    void failedMessageKeepsErrorAndOptionalRun() {
        MessageExchange exchange = exchange("k1", "hello", NOW);
        repository.addExchange(exchange, "sendMessage");
        Message assistant = exchange.assistantMessage();
        MessageError error = new MessageError(MessageErrorCode.QUOTA_EXCEEDED, "workspace quota exceeded", 429);
        assistant.fail(error, Optional.empty(), NOW.plusSeconds(1));

        repository.update(assistant, MessageStatus.IN_PROGRESS, "sendMessage");

        Message stored = repository
                .findExchange(conversation.id(), new IdempotencyKey("k1"))
                .orElseThrow()
                .assistantMessage();
        assertThat(stored.status()).isEqualTo(MessageStatus.FAILED);
        assertThat(stored.error()).contains(error);
        assertThat(stored.runId()).isEmpty();
    }

    @Test
    void outcomeUnknownMessageKeepsErrorHttpStatusAndRecordsHistory() {
        MessageExchange exchange = exchange("k1", "hello", NOW);
        repository.addExchange(exchange, "sendMessage");
        Message assistant = exchange.assistantMessage();
        AgentRunId run = AgentRunId.newId();
        MessageError error = new MessageError(MessageErrorCode.UPSTREAM_TIMEOUT, "upstream request timed out", 504);
        assistant.markOutcomeUnknown(error, Optional.of(run), NOW.plusSeconds(1));

        assertThat(repository.update(assistant, MessageStatus.IN_PROGRESS, "sendMessage"))
                .isTrue();

        Message stored = repository
                .findExchange(conversation.id(), new IdempotencyKey("k1"))
                .orElseThrow()
                .assistantMessage();
        assertThat(stored.status()).isEqualTo(MessageStatus.OUTCOME_UNKNOWN);
        assertThat(stored.error()).contains(error);
        assertThat(stored.runId()).contains(run);
        assertThat(stored.completedAt()).contains(NOW.plusSeconds(1));
        assertThat(history(assistant.id()))
                .containsExactly("null>IN_PROGRESS:sendMessage", "IN_PROGRESS>OUTCOME_UNKNOWN:sendMessage");
    }

    @Test
    void failedMessageStoresOriginalHttpStatus() {
        MessageExchange exchange = exchange("k1", "hello", NOW);
        repository.addExchange(exchange, "sendMessage");
        Message assistant = exchange.assistantMessage();
        assistant.fail(
                new MessageError(MessageErrorCode.UPSTREAM_UNAVAILABLE, "upstream service unavailable", 503),
                Optional.empty(),
                NOW.plusSeconds(1));

        repository.update(assistant, MessageStatus.IN_PROGRESS, "sendMessage");

        assertThat(jdbcClient
                        .sql("SELECT error_http_status FROM message WHERE message_id = :id")
                        .param("id", assistant.id().value())
                        .query(Integer.class)
                        .single())
                .isEqualTo(503);
    }

    @Test
    void legacyFailureWithoutHttpStatusFallsBackToRepresentativeStatus() {
        MessageExchange exchange = exchange("k1", "hello", NOW);
        repository.addExchange(exchange, "sendMessage");
        Message assistant = exchange.assistantMessage();
        assistant.fail(
                new MessageError(MessageErrorCode.UPSTREAM_UNAVAILABLE, "upstream service unavailable", 503),
                Optional.empty(),
                NOW.plusSeconds(1));
        repository.update(assistant, MessageStatus.IN_PROGRESS, "sendMessage");
        jdbcClient
                .sql("UPDATE message SET error_http_status = NULL WHERE message_id = :id")
                .param("id", assistant.id().value())
                .update();

        Message stored = repository
                .findExchange(conversation.id(), new IdempotencyKey("k1"))
                .orElseThrow()
                .assistantMessage();
        assertThat(stored.error().orElseThrow().httpStatus()).isEqualTo(502);
    }

    @Test
    void errorHttpStatusColumnRejectsOutOfRangeOrOrphanStatus() {
        MessageExchange exchange = exchange("k1", "hello", NOW);
        repository.addExchange(exchange, "sendMessage");

        assertThatThrownBy(() -> jdbcClient
                        .sql("UPDATE message SET error_http_status = 503 WHERE message_id = :id")
                        .param("id", exchange.assistantMessage().id().value())
                        .update())
                .isInstanceOf(DataIntegrityViolationException.class);
        assertThatThrownBy(() -> jdbcClient
                        .sql("""
                                UPDATE message
                                SET status = 'FAILED', completed_at = now(), error_code = 'INTERNAL_ERROR',
                                    error_message = 'internal error', error_http_status = 200
                                WHERE message_id = :id
                                """)
                        .param("id", exchange.assistantMessage().id().value())
                        .update())
                .isInstanceOf(DataIntegrityViolationException.class);
    }

    @Test
    void contextHoldsUserAndCompletedMessagesInCreationOrder() {
        MessageExchange first = exchange("k1", "q1", NOW);
        repository.addExchange(first, "sendMessage");
        first.assistantMessage().complete(AgentRunId.newId(), "a1", NOW.plusSeconds(1));
        repository.update(first.assistantMessage(), MessageStatus.IN_PROGRESS, "sendMessage");
        MessageExchange second = exchange("k2", "q2", NOW.plusSeconds(2));
        repository.addExchange(second, "sendMessage");

        List<Message> context = repository.listConversationContext(conversation.id(), 100);

        assertThat(context).extracting(m -> m.content().orElse("-")).containsExactly("q1", "a1", "q2");
        assertThat(repository.listConversationContext(conversation.id(), 2))
                .extracting(m -> m.content().orElse("-"))
                .containsExactly("a1", "q2");
    }

    @Test
    void pagesFollowCreationOrderWithStableCursor() {
        for (int i = 0; i < 3; i++) {
            repository.addExchange(exchange("k" + i, "q" + i, NOW.plusSeconds(i)), "sendMessage");
        }
        List<String> roles = new ArrayList<>();
        Optional<String> token = Optional.empty();
        int pages = 0;
        do {
            MessagePage page = repository.listMessages(conversation.id(), 4, token);
            page.items().forEach(m -> roles.add(m.role() + ":" + m.content().orElse("-")));
            token = page.nextPageToken();
            pages++;
        } while (token.isPresent());

        assertThat(pages).isEqualTo(2);
        assertThat(roles).containsExactly("USER:q0", "ASSISTANT:-", "USER:q1", "ASSISTANT:-", "USER:q2", "ASSISTANT:-");
    }

    @Test
    void malformedPageTokenIsRejected() {
        assertThatThrownBy(() -> repository.listMessages(conversation.id(), 10, Optional.of("not-a-token")))
                .isInstanceOf(InvalidPageTokenException.class);
    }

    @Test
    void statusColumnRejectsUserMessageOutsideAccepted() {
        MessageExchange exchange = exchange("k1", "hello", NOW);
        repository.addExchange(exchange, "sendMessage");

        assertThatThrownBy(() -> jdbcClient
                        .sql("UPDATE message SET status = 'COMPLETED', completed_at = now() WHERE message_id = :id")
                        .param("id", exchange.userMessage().id().value())
                        .update())
                .isInstanceOf(DataIntegrityViolationException.class);
    }

    @Test
    void failedStatusRequiresErrorCode() {
        MessageExchange exchange = exchange("k1", "hello", NOW);
        repository.addExchange(exchange, "sendMessage");

        assertThatThrownBy(() -> jdbcClient
                        .sql("UPDATE message SET status = 'FAILED', completed_at = now() WHERE message_id = :id")
                        .param("id", exchange.assistantMessage().id().value())
                        .update())
                .isInstanceOf(DataIntegrityViolationException.class);
    }

    /** 이력 행: {@code from>to:reason}, 발생 순. */
    private List<String> history(MessageId id) {
        return jdbcClient
                .sql("""
                        SELECT from_status, to_status, reason FROM message_status_history
                        WHERE message_id = :id ORDER BY id
                        """)
                .param("id", id.value())
                .query((rs, rowNum) ->
                        rs.getString("from_status") + ">" + rs.getString("to_status") + ":" + rs.getString("reason"))
                .list();
    }
}
