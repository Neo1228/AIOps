package aiops.target.chat.openai.api;

import com.fasterxml.jackson.annotation.JsonProperty;
import jakarta.validation.Valid;
import jakarta.validation.constraints.NotEmpty;
import java.util.List;

/** OpenAI 호환 Chat Completions 요청. */
public record ChatCompletionRequest(
        String model,
        @NotEmpty List<@Valid Message> messages,
        Boolean stream,
        @JsonProperty("max_tokens") Integer maxTokens) {

    public record Message(String role, String content) {}
}
