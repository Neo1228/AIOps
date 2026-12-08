package aiops.target.chat.openai.application;

import static org.assertj.core.api.Assertions.assertThat;

import java.util.List;
import java.util.Map;
import org.junit.jupiter.api.Test;

class OpenAiStreamChunksTests {

    @Test
    void roleChunkHasOpenAiShape() {
        Map<String, Object> chunk = OpenAiStreamChunks.role("chatcmpl-1", 1700000000L, "aiops-chat-small");

        assertThat(chunk)
                .containsEntry("id", "chatcmpl-1")
                .containsEntry("object", "chat.completion.chunk")
                .containsEntry("created", 1700000000L)
                .containsEntry("model", "aiops-chat-small");
        assertThat(choices(chunk).getFirst()).containsEntry("index", 0).containsEntry("finish_reason", null);
        assertThat(delta(chunk)).containsEntry("role", "assistant");
    }

    @Test
    void contentAndFinishChunks() {
        Map<String, Object> content = OpenAiStreamChunks.content("id", 1L, "m", "hello");
        Map<String, Object> finish = OpenAiStreamChunks.finish("id", 1L, "m");

        assertThat(delta(content)).containsEntry("content", "hello");
        assertThat(choices(finish).getFirst()).containsEntry("finish_reason", "stop");
    }

    @Test
    void errorChunkCarriesMessageAndType() {
        assertThat(OpenAiStreamChunks.error("boom", "upstream_error"))
                .containsEntry("error", Map.of("message", "boom", "type", "upstream_error"));
    }

    @SuppressWarnings("unchecked")
    private static List<Map<String, Object>> choices(Map<String, Object> chunk) {
        return (List<Map<String, Object>>) chunk.get("choices");
    }

    @SuppressWarnings("unchecked")
    private static Map<String, Object> delta(Map<String, Object> chunk) {
        return (Map<String, Object>) choices(chunk).getFirst().get("delta");
    }
}
