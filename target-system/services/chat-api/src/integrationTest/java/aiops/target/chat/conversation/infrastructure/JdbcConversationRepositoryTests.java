package aiops.target.chat.conversation.infrastructure;

import static org.assertj.core.api.Assertions.assertThat;

import aiops.target.chat.ChatDatabaseTest;
import aiops.target.chat.TestConversations;
import aiops.target.chat.conversation.domain.AgentId;
import aiops.target.chat.conversation.domain.Conversation;
import aiops.target.chat.conversation.domain.ConversationId;
import aiops.target.chat.conversation.domain.WorkspaceId;
import java.time.Instant;
import java.util.Optional;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.jdbc.core.simple.JdbcClient;

@ChatDatabaseTest
class JdbcConversationRepositoryTests {

    private static final Instant NOW = Instant.parse("2026-11-27T10:00:00.123456Z");

    @Autowired
    JdbcConversationRepository repository;

    @Autowired
    JdbcClient jdbcClient;

    TestConversations conversations;

    @BeforeEach
    void setUp() {
        conversations = new TestConversations(repository, jdbcClient);
    }

    @AfterEach
    void tearDown() {
        conversations.deleteAll();
    }

    @Test
    void storedConversationIsFoundByIdAndIdempotencyKey() {
        Conversation conversation = conversations.create(NOW);

        assertThat(repository.findById(conversation.id())).contains(conversation);
        assertThat(repository.findByIdempotencyKey(conversation.idempotencyKey()))
                .contains(conversation);
        assertThat(repository.findById(ConversationId.newId())).isEmpty();
    }

    @Test
    void addReturnsFalseForDuplicateIdempotencyKey() {
        Conversation first = conversations.create(NOW);
        Conversation duplicate = new Conversation(
                ConversationId.newId(),
                WorkspaceId.newId(),
                AgentId.newId(),
                Optional.empty(),
                first.idempotencyKey(),
                NOW);

        assertThat(repository.add(duplicate)).isFalse();
        assertThat(repository.findById(duplicate.id())).isEmpty();
    }
}
