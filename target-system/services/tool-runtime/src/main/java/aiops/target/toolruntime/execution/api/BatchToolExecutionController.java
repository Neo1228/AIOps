package aiops.target.toolruntime.execution.api;

import aiops.target.shared.kernel.IdempotencyKey;
import aiops.target.toolruntime.execution.application.BatchToolExecutionService;
import aiops.target.toolruntime.execution.domain.BatchToolCall;
import aiops.target.toolruntime.execution.domain.ToolExecutionRequest;
import aiops.target.toolruntime.tool.domain.ToolName;
import jakarta.validation.Valid;
import java.util.List;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RestController;

/** 계약 contracts/http/tool-runtime.openapi.yaml {@code batchToolExecutions}. */
@RestController
public class BatchToolExecutionController {

    private final BatchToolExecutionService service;

    public BatchToolExecutionController(BatchToolExecutionService service) {
        this.service = service;
    }

    /**
     * operationId {@code executeToolBatch}. 호출별 멱등 키로 병렬 실행하고 요청 순서대로 결과를 반환한다.
     *
     * <p>개별 호출의 거절·실패는 200 응답의 항목 상태로 반환한다. 요청 자체 오류만 400.
     */
    @PostMapping("/v1/tool-executions/batch")
    public BatchToolExecutionResponse executeToolBatch(@Valid @RequestBody BatchToolExecutionRequest request) {
        List<BatchToolCall> calls = request.calls().stream()
                .map(call -> new BatchToolCall(
                        new IdempotencyKey(call.idempotencyKey()),
                        new ToolExecutionRequest(
                                request.workspaceId(),
                                request.runId(),
                                call.toolCallId(),
                                new ToolName(call.toolName()),
                                call.arguments())))
                .toList();
        return BatchToolExecutionResponse.from(service.execute(calls));
    }
}
