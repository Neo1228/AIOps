package aiops.target.chat.conversation.api;

import static org.assertj.core.api.Assertions.assertThat;

import java.nio.file.Files;
import java.nio.file.Path;
import org.junit.jupiter.api.Test;
import org.springframework.core.io.ClassPathResource;

class ChatUiResourceTests {

    @Test
    void inlineStaticUiIsRemoved() {
        assertThat(new ClassPathResource("static/index.html").exists()).isFalse();
        assertThat(Path.of("src/main/resources/static/index.html")).doesNotExist();
    }

    @Test
    void shadcnSourceUiIsPresent() throws Exception {
        Path packageJson = Path.of("ui/package.json");
        Path app = Path.of("ui/src/App.tsx");

        assertThat(packageJson).exists();
        assertThat(app).exists();
        assertThat(Files.readString(app))
                .contains("@/components/ui/button")
                .contains("@/components/ui/dialog")
                .contains("인프라 증거");
    }
}
