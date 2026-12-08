package aiops.target.chat.conversation.infrastructure;

import static org.assertj.core.api.Assertions.assertThat;

import aiops.target.chat.ChatDatabaseTest;
import aiops.target.chat.TestConversations;
import aiops.target.chat.conversation.domain.AttachmentId;
import aiops.target.chat.conversation.domain.Conversation;
import aiops.target.chat.conversation.domain.ConversationAttachment;
import java.time.Instant;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.jdbc.core.simple.JdbcClient;

/** Compose PostgreSQL: V8 tsvector·GIN 검색, 교체, 삭제. */
@ChatDatabaseTest
class JdbcConversationAttachmentRepositoryTests {

    @Autowired
    JdbcConversationAttachmentRepository repository;

    @Autowired
    JdbcConversationRepository conversationRepository;

    @Autowired
    JdbcClient jdbcClient;

    private Conversation conversation;

    @BeforeEach
    void setUp() {
        conversation = new TestConversations(conversationRepository, jdbcClient).create(Instant.now());
    }

    @Test
    void searchesAttachmentContentWithSnippetAndRank() {
        ConversationAttachment attachment = attachment("notes.md", "quota policy and token budget");
        assertThat(repository.add(attachment)).isTrue();

        var hits = repository.search(conversation.id(), "quota", 5);

        assertThat(hits).singleElement().satisfies(hit -> {
            assertThat(hit.attachmentId()).isEqualTo(attachment.id());
            assertThat(hit.filename()).isEqualTo("notes.md");
            assertThat(hit.snippet()).contains("quota");
            assertThat(hit.rank()).isGreaterThan(0.0);
        });
    }

    @Test
    void returnsEmptyForUnmatchedAndSupportsUpdateDelete() {
        ConversationAttachment attachment = attachment("notes.txt", "unrelated content");
        assertThat(repository.add(attachment)).isTrue();
        ConversationAttachment updated = new ConversationAttachment(
                attachment.id(),
                attachment.conversationId(),
                "notes.txt",
                "text/plain",
                "quota appears now",
                attachment.createdAt());

        assertThat(repository.search(conversation.id(), "quota", 5)).isEmpty();
        assertThat(repository.update(updated)).isTrue();
        assertThat(repository.search(conversation.id(), "quota", 5)).hasSize(1);
        assertThat(repository.delete(conversation.id(), attachment.id())).isTrue();
        assertThat(repository.find(conversation.id(), attachment.id())).isEmpty();
    }

    private ConversationAttachment attachment(String filename, String content) {
        return new ConversationAttachment(
                AttachmentId.newId(), conversation.id(), filename, "text/plain", content, Instant.now());
    }
}
