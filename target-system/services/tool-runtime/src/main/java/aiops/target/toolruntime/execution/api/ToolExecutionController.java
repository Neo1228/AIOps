package aiops.target.toolruntime.execution.api;

import aiops.target.shared.web.StandardHeaders;
import aiops.target.toolruntime.execution.application.ToolExecutionService;
import aiops.target.toolruntime.execution.domain.IdempotencyKey;
import aiops.target.toolruntime.execution.domain.ToolExecution;
import aiops.target.toolruntime.execution.domain.ToolExecutionRequest;
import aiops.target.toolruntime.tool.domain.ToolName;
import jakarta.validation.Valid;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Size;
import java.net.URI;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestHeader;
import org.springframework.web.bind.annotation.RestController;

/** 계약 contracts/http/tool-runtime.openapi.yaml {@code tool-executions}. */
@RestController
public class ToolExecutionController {

    private final ToolExecutionService service;

    public ToolExecutionController(ToolExecutionService service) {
        this.service = service;
    }

    /**
     * operationId {@code executeTool}. 성공 시 201 + COMPLETED 실행 기록. 같은 멱등 키·같은 본문 재요청은 같은 응답.
     *
     * <p>오류: 미등록 툴 404, 입력 오류 422, 실행 오류 502, 실행 timeout 504.
     */
    @PostMapping("/v1/tool-executions")
    public ResponseEntity<ToolExecutionResponse> executeTool(
            @RequestHeader(StandardHeaders.IDEMPOTENCY_KEY) @NotBlank @Size(max = IdempotencyKey.MAX_LENGTH)
                    String idempotencyKey,
            @Valid @RequestBody ExecuteToolRequest request) {
        ToolExecution execution = service.executeTool(
                new IdempotencyKey(idempotencyKey),
                new ToolExecutionRequest(
                        request.workspaceId(),
                        request.runId(),
                        request.toolCallId(),
                        new ToolName(request.toolName()),
                        request.arguments()));
        return ResponseEntity.created(URI.create("/v1/tool-executions/" + execution.invocationId()))
                .body(ToolExecutionResponse.from(execution));
    }
}
