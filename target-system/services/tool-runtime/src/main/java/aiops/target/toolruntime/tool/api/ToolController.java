package aiops.target.toolruntime.tool.api;

import aiops.target.toolruntime.tool.domain.ToolRegistry;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RestController;

/** 계약 contracts/http/tool-runtime.openapi.yaml {@code tools}. */
@RestController
public class ToolController {

    private final ToolRegistry registry;

    public ToolController(ToolRegistry registry) {
        this.registry = registry;
    }

    /** operationId {@code listTools}. 허용 목록의 툴 정의 전부 (이름 오름차순). */
    @GetMapping("/v1/tools")
    public ToolListResponse listTools() {
        return new ToolListResponse(registry.listDefinitions().stream()
                .map(ToolDefinitionResponse::from)
                .toList());
    }
}
