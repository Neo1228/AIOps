package aiops.target.chat.conversation.api;

import static org.assertj.core.api.Assertions.assertThat;

import java.nio.charset.StandardCharsets;
import org.junit.jupiter.api.Test;
import org.springframework.core.io.ClassPathResource;

class ChatUiResourceTests {

    @Test
    void servesChatUiFromClasspath() throws Exception {
        ClassPathResource resource = new ClassPathResource("static/index.html");

        assertThat(resource.exists()).isTrue();
        String html = resource.getContentAsString(StandardCharsets.UTF_8);
        assertThat(html).contains("AIOps Chat").contains("/v1/conversations").contains("/messages");
    }
}
