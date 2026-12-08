package aiops.target.chat.config;

import static org.assertj.core.api.Assertions.assertThat;

import aiops.target.chat.conversation.domain.ConversationId;
import aiops.target.chat.conversation.domain.ConversationSummaryRecord;
import aiops.target.chat.conversation.domain.MessageId;
import aiops.target.chat.conversation.infrastructure.InMemoryConversationSummaryRepository;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.time.ZoneOffset;
import org.junit.jupiter.api.Test;

class ConversationSummaryCleanupTests {

    private static final Instant NOW = Instant.parse("2026-12-08T10:00:00Z");

    @Test
    void deletesSummariesOlderThanTtl() {
        InMemoryConversationSummaryRepository summaries = new InMemoryConversationSummaryRepository();
        ConversationId oldConversation = ConversationId.newId();
        ConversationId freshConversation = ConversationId.newId();
        summaries.save(new ConversationSummaryRecord(
                oldConversation, "old", MessageId.newId(), NOW.minus(Duration.ofDays(91))));
        summaries.save(new ConversationSummaryRecord(
                freshConversation, "fresh", MessageId.newId(), NOW.minus(Duration.ofDays(1))));
        ConversationSummaryCleanup cleanup =
                new ConversationSummaryCleanup(summaries, Clock.fixed(NOW, ZoneOffset.UTC), Duration.ofDays(90));

        cleanup.cleanup();

        assertThat(summaries.find(oldConversation)).isEmpty();
        assertThat(summaries.find(freshConversation)).isPresent();
    }
}
