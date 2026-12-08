package aiops.target.chat.openai.api;

import aiops.target.chat.conversation.domain.AgentOrchestratorFailedException;
import aiops.target.chat.conversation.domain.AgentRunRejectedException;
import aiops.target.chat.conversation.domain.InputMessage;
import aiops.target.chat.conversation.domain.MessageRole;
import aiops.target.chat.openai.application.OpenAiChatService;
import aiops.target.chat.openai.application.OpenAiStreamingService;
import jakarta.validation.Valid;
import java.time.Instant;
import java.util.List;
import java.util.Map;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RestController;

/** OpenAI 호환 API. 외부 채팅 UI가 target 에이전트를 모델처럼 사용하는 경로. */
@RestController
public class OpenAiCompatibleController {

    private final OpenAiChatService service;
    private final OpenAiStreamingService streaming;

    public OpenAiCompatibleController(OpenAiChatService service, OpenAiStreamingService streaming) {
        this.service = service;
        this.streaming = streaming;
    }

    @GetMapping("/v1/models")
    public ModelListResponse models() {
        return new ModelListResponse(
                "list",
                service.models().stream()
                        .map(model -> new ModelListResponse.Model(model, "model", "aiops-target"))
                        .toList());
    }

    @PostMapping("/v1/chat/completions")
    public ResponseEntity<?> complete(@Valid @RequestBody ChatCompletionRequest request) {
        List<InputMessage> messages = request.messages().stream()
                .filter(message -> !"system".equalsIgnoreCase(message.role()))
                .map(message -> new InputMessage(role(message.role()), message.content()))
                .toList();
        if (Boolean.TRUE.equals(request.stream())) {
            return ResponseEntity.ok()
                    .contentType(org.springframework.http.MediaType.TEXT_EVENT_STREAM)
                    .body(streaming.stream(request.model(), messages));
        }
        try {
            OpenAiChatService.ChatCompletionResult result = service.complete(request.model(), messages);
            int total = result.promptTokens() + result.completionTokens();
            return ResponseEntity.ok(new ChatCompletionResponse(
                    "chatcmpl-" + result.runId(),
                    "chat.completion",
                    Instant.now().getEpochSecond(),
                    result.model(),
                    List.of(new ChatCompletionResponse.Choice(
                            0, new ChatCompletionResponse.Message("assistant", result.content()), "stop")),
                    new ChatCompletionResponse.Usage(result.promptTokens(), result.completionTokens(), total)));
        } catch (AgentRunRejectedException e) {
            return ResponseEntity.status(HttpStatus.TOO_MANY_REQUESTS)
                    .body(Map.of("error", Map.of("message", e.getMessage(), "type", "rate_limit_error")));
        } catch (AgentOrchestratorFailedException e) {
            return ResponseEntity.status(HttpStatus.BAD_GATEWAY)
                    .body(Map.of("error", Map.of("message", e.getMessage(), "type", "upstream_error")));
        } catch (RuntimeException e) {
            return ResponseEntity.badRequest()
                    .body(Map.of("error", Map.of("message", e.getMessage(), "type", "invalid_request_error")));
        }
    }

    private static MessageRole role(String role) {
        return "assistant".equalsIgnoreCase(role) ? MessageRole.ASSISTANT : MessageRole.USER;
    }
}
