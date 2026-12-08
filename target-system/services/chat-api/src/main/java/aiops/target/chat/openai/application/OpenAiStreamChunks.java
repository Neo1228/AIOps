package aiops.target.chat.openai.application;

import java.util.LinkedHashMap;
import java.util.Map;

/** OpenAI Chat Completions 스트리밍 chunk. */
public final class OpenAiStreamChunks {

    private OpenAiStreamChunks() {}

    public static Map<String, Object> role(String id, long created, String model) {
        return chunk(id, created, model, Map.of("role", "assistant"), null);
    }

    public static Map<String, Object> content(String id, long created, String model, String content) {
        return chunk(id, created, model, Map.of("content", content), null);
    }

    public static Map<String, Object> finish(String id, long created, String model) {
        return chunk(id, created, model, Map.of(), "stop");
    }

    public static Map<String, Object> error(String message, String type) {
        return Map.of("error", Map.of("message", message, "type", type));
    }

    private static Map<String, Object> chunk(
            String id, long created, String model, Map<String, Object> delta, String finishReason) {
        Map<String, Object> choice = new LinkedHashMap<>();
        choice.put("index", 0);
        choice.put("delta", delta);
        choice.put("finish_reason", finishReason);
        Map<String, Object> chunk = new LinkedHashMap<>();
        chunk.put("id", id);
        chunk.put("object", "chat.completion.chunk");
        chunk.put("created", created);
        chunk.put("model", model);
        chunk.put("choices", java.util.List.of(choice));
        return chunk;
    }
}
