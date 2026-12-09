package aiops.target.chat.conversation.application;

import static org.assertj.core.api.Assertions.assertThat;

import org.junit.jupiter.api.Test;

class EvidenceMarkdownTests {

    @Test
    void removesInventedHostFromEvidenceImage() {
        assertThat(EvidenceMarkdown.normalize("![Metrics](https://example.com/v1/evidence/2026-12-08/metrics.png)"))
                .isEqualTo("![Metrics](/v1/evidence/2026-12-08/metrics.png)");
    }

    @Test
    void keepsRelativeAndNonEvidenceMarkdown() {
        assertThat(EvidenceMarkdown.normalize("![M](/v1/evidence/2026-12-08/metrics.png)"))
                .isEqualTo("![M](/v1/evidence/2026-12-08/metrics.png)");
        assertThat(EvidenceMarkdown.normalize("![x](https://example.com/other.png)"))
                .isEqualTo("![x](https://example.com/other.png)");
    }
}
