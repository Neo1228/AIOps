package aiops.target.chat.conversation.domain;

import static org.assertj.core.api.Assertions.assertThat;

import java.util.List;
import org.junit.jupiter.api.Test;

class ConversationSummaryTests {

    @Test
    void keepsRolesAndClipsMessageContent() {
        String summary = ConversationSummary.of(List.of(
                new InputMessage(MessageRole.USER, "질문 ".repeat(100)), new InputMessage(MessageRole.ASSISTANT, "답변")));

        assertThat(summary).startsWith("Earlier conversation summary");
        assertThat(summary).contains("USER:").contains("ASSISTANT:").contains("...");
        assertThat(summary.length()).isLessThanOrEqualTo(ConversationSummary.MAX_SUMMARY_CHARS);
    }

    @Test
    void stopsAtSummaryBudget() {
        String summary = ConversationSummary.of(java.util.stream.IntStream.range(0, 100)
                .mapToObj(index -> new InputMessage(MessageRole.USER, "message-" + index + "x".repeat(150)))
                .toList());

        assertThat(summary.length()).isLessThanOrEqualTo(ConversationSummary.MAX_SUMMARY_CHARS);
    }

    @Test
    void mergeKeepsNewestSummaryContentWhenOverBudget() {
        String old = "Earlier conversation summary (extractive):\n" + "old ".repeat(800);
        String fresh = "Earlier conversation summary (extractive):\n" + "fresh-fact ".repeat(200);

        String merged = ConversationSummary.merge(old, fresh);

        assertThat(merged.length()).isLessThanOrEqualTo(ConversationSummary.MAX_SUMMARY_CHARS);
        assertThat(merged).contains("fresh-fact");
    }

    @Test
    void emptyInputReturnsEmptySummary() {
        assertThat(ConversationSummary.of(List.of())).isEmpty();
    }
}
