package aiops.target.toolruntime.tool.api;

import aiops.target.toolruntime.tool.domain.RegisteredTool;
import aiops.target.toolruntime.tool.domain.ToolArguments;
import aiops.target.toolruntime.tool.domain.ToolName;
import aiops.target.toolruntime.tool.domain.ToolRegistry;
import jakarta.validation.Valid;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RestController;

/** 계약 contracts/http/tool-runtime.openapi.yaml {@code tool-input-validation}. */
@RestController
public class ToolInputValidationController {

    private final ToolRegistry registry;

    public ToolInputValidationController(ToolRegistry registry) {
        this.registry = registry;
    }

    /**
     * operationId {@code validateToolInput}. 실행 없이 입력 스키마만 검증하고 기본값을 적용한다.
     *
     * <p>오류: 미등록 툴 404, 스키마 위반 422.
     */
    @PostMapping("/v1/tools/{tool_name}/validate")
    public ToolInputValidationResponse validateToolInput(
            @PathVariable("tool_name") String toolName, @Valid @RequestBody ValidateToolInputRequest request) {
        RegisteredTool tool = registry.getTool(new ToolName(toolName));
        ToolArguments arguments = tool.definition().inputSchema().validate(request.arguments());
        return new ToolInputValidationResponse(tool.definition().name().value(), arguments.asMap());
    }
}
