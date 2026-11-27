package aiops.target.llmgateway.invocation.api;

import aiops.target.llmgateway.invocation.application.InvokeModelCommand;
import aiops.target.llmgateway.invocation.application.ModelInvocationService;
import aiops.target.llmgateway.invocation.domain.AgentRunId;
import aiops.target.llmgateway.invocation.domain.IdempotencyKey;
import aiops.target.llmgateway.invocation.domain.ModelAlias;
import aiops.target.llmgateway.invocation.domain.ModelInvocation;
import aiops.target.llmgateway.invocation.domain.ModelMessage;
import aiops.target.llmgateway.invocation.domain.ModelPrompt;
import aiops.target.llmgateway.invocation.domain.ModelTool;
import aiops.target.llmgateway.invocation.domain.ReservationId;
import aiops.target.llmgateway.invocation.domain.ToolCall;
import aiops.target.llmgateway.invocation.domain.Traceparent;
import aiops.target.llmgateway.invocation.domain.WorkspaceId;
import aiops.target.shared.web.StandardHeaders;
import jakarta.validation.Valid;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Pattern;
import jakarta.validation.constraints.Size;
import java.net.URI;
import java.util.List;
import java.util.Optional;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestHeader;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

/** 계약 contracts/http/llm-gateway.openapi.yaml {@code model-invocations}. */
@RestController
@RequestMapping("/v1/model-invocations")
public class ModelInvocationController {

    private final ModelInvocationService service;

    public ModelInvocationController(ModelInvocationService service) {
        this.service = service;
    }

    /** operationId {@code invokeModel}. 같은 멱등 키·같은 본문 재요청은 같은 201 응답. */
    @PostMapping
    public ResponseEntity<ModelInvocationResponse> invokeModel(
            @RequestHeader(StandardHeaders.IDEMPOTENCY_KEY) @NotBlank @Size(max = IdempotencyKey.MAX_LENGTH)
                    String idempotencyKey,
            @RequestHeader(name = StandardHeaders.TRACEPARENT, required = false) @Pattern(regexp = Traceparent.FORMAT)
                    String traceparent,
            @Valid @RequestBody InvokeModelRequest request) {
        ModelInvocation invocation = service.invokeModel(
                new IdempotencyKey(idempotencyKey),
                toCommand(request),
                Optional.ofNullable(traceparent).map(Traceparent::new));
        return ResponseEntity.created(URI.create("/v1/model-invocations/" + invocation.id()))
                .body(ModelInvocationResponse.from(invocation));
    }

    private static InvokeModelCommand toCommand(InvokeModelRequest request) {
        List<ModelMessage> messages = request.messages().stream()
                .map(m -> new ModelMessage(m.role(), m.content(), m.toolCallId(), toToolCalls(m.toolCalls())))
                .toList();
        List<ModelTool> tools = request.tools() == null
                ? List.of()
                : request.tools().stream()
                        .map(t -> new ModelTool(t.toolName(), t.description(), t.inputSchema()))
                        .toList();
        return new InvokeModelCommand(
                new WorkspaceId(request.workspaceId()),
                new AgentRunId(request.runId()),
                new ReservationId(request.reservationId()),
                new ModelPrompt(new ModelAlias(request.model()), messages, tools, request.maxOutputTokens()));
    }

    private static List<ToolCall> toToolCalls(List<InvokeModelRequest.ToolCallBody> toolCalls) {
        return toolCalls == null
                ? List.of()
                : toolCalls.stream()
                        .map(c -> new ToolCall(c.toolCallId(), c.toolName(), c.arguments()))
                        .toList();
    }
}
