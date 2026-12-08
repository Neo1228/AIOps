package aiops.target.chat.conversation.domain;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import java.time.Instant;
import java.util.List;
import org.junit.jupiter.api.Test;

class ConversationAttachmentTests {

    private static final Instant NOW = Instant.parse("2026-12-08T00:00:00Z");

    @Test
    void defaultsMediaTypeAndBuildsContextText() {
        ConversationAttachment first = attachment("a.txt", null, "alpha");
        ConversationAttachment second = attachment("b.md", "text/markdown", "beta");

        String text = ConversationAttachment.contextText(List.of(first, second));

        assertThat(first.mediaType()).isEqualTo("text/plain");
        assertThat(text)
                .contains("Attached file: a.txt")
                .contains("alpha")
                .contains("Attached file: b.md")
                .contains("beta");
    }

    @Test
    void truncatesContextAtEightThousandCharacters() {
        ConversationAttachment attachment =
                attachment("long.txt", "text/plain", "x".repeat(ConversationAttachment.MAX_CONTENT_CHARS));

        String text = ConversationAttachment.contextText(List.of(attachment, attachment));

        assertThat(text.length()).isLessThanOrEqualTo(ConversationAttachment.MAX_CONTEXT_CHARS);
        assertThat(text).endsWith("[truncated]");
    }

    @Test
    void rejectsInvalidFilenameMediaTypeAndContent() {
        assertThatThrownBy(() -> attachment(" ", "text/plain", "x"))
                .isInstanceOf(InvalidAttachmentException.class)
                .hasMessageContaining("filename");
        assertThatThrownBy(() -> attachment("a.txt", "application/pdf", "x"))
                .isInstanceOf(InvalidAttachmentException.class)
                .hasMessageContaining("media type");
        assertThatThrownBy(() -> attachment("a.txt", "text/plain", ""))
                .isInstanceOf(InvalidAttachmentException.class)
                .hasMessageContaining("empty");
        assertThatThrownBy(() ->
                        attachment("a.txt", "text/plain", "x".repeat(ConversationAttachment.MAX_CONTENT_CHARS + 1)))
                .isInstanceOf(InvalidAttachmentException.class)
                .hasMessageContaining("exceeds");
    }

    @Test
    void rejectsFilenameLongerThanLimit() {
        assertThatThrownBy(
                        () -> attachment("x".repeat(ConversationAttachment.MAX_FILENAME_CHARS + 1), "text/plain", "x"))
                .isInstanceOf(InvalidAttachmentException.class)
                .hasMessageContaining("filename");
    }

    @Test
    void emptyListProducesEmptyContext() {
        assertThat(ConversationAttachment.contextText(List.of())).isEmpty();
    }

    private static ConversationAttachment attachment(String filename, String mediaType, String content) {
        return new ConversationAttachment(
                AttachmentId.newId(), ConversationId.newId(), filename, mediaType, content, NOW);
    }
}
