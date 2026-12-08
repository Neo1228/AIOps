package aiops.target.orchestrator.summary.api;

import aiops.target.orchestrator.run.domain.InputMessage;
import aiops.target.orchestrator.run.domain.MessageRole;
import aiops.target.orchestrator.run.domain.PropagationContext;
import aiops.target.orchestrator.run.domain.WorkspaceId;
import aiops.target.orchestrator.summary.application.SummarizeConversation;
import aiops.target.shared.kernel.IdempotencyKey;
import aiops.target.shared.web.HeaderNames;
import jakarta.validation.Valid;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Size;
import java.util.List;
import java.util.Optional;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestHeader;
import org.springframework.web.bind.annotation.RestController;

/** 계약 contracts/http/agent-orchestrator.openapi.yaml {@code conversation-summaries}. */
@RestController
public class ConversationSummaryController {

    private final SummarizeConversation summaries;

    public ConversationSummaryController(SummarizeConversation summaries) {
        this.summaries = summaries;
    }

    @PostMapping("/v1/conversation-summaries")
    public SummaryResponse summarize(
            @RequestHeader(HeaderNames.IDEMPOTENCY_KEY) @NotBlank @Size(max = IdempotencyKey.MAX_LENGTH)
                    String idempotencyKey,
            @RequestHeader(name = HeaderNames.TRACEPARENT, required = false) String traceparent,
            @Valid @RequestBody SummaryRequest request) {
        WorkspaceId workspaceId = new WorkspaceId(request.workspaceId());
        PropagationContext context = new PropagationContext(Optional.ofNullable(traceparent), workspaceId);
        List<InputMessage> messages = request.messages().stream()
                .map(message -> new InputMessage(role(message.role()), message.content()))
                .toList();
        SummarizeConversation.Summary summary = summaries.summarize(workspaceId, messages, idempotencyKey, context);
        return new SummaryResponse(
                summary.content(),
                summary.model(),
                summary.usage().inputTokens(),
                summary.usage().outputTokens(),
                summary.promptVersion());
    }

    private static MessageRole role(String role) {
        return switch (role == null ? "" : role.toUpperCase()) {
            case "USER" -> MessageRole.USER;
            case "ASSISTANT" -> MessageRole.ASSISTANT;
            default -> throw new IllegalArgumentException("unsupported summary message role: " + role);
        };
    }
}
