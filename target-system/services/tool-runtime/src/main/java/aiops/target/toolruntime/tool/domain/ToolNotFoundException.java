package aiops.target.toolruntime.tool.domain;

import aiops.target.shared.kernel.ToolName;

/** 허용 목록(레지스트리)에 없는 툴 이름. HTTP {@code 404 TOOL_NOT_FOUND}. */
public class ToolNotFoundException extends RuntimeException {

    private static final long serialVersionUID = 1L;

    private final transient ToolName toolName;

    public ToolNotFoundException(ToolName toolName) {
        super("tool is not registered: " + toolName);
        this.toolName = toolName;
    }

    public ToolName toolName() {
        return toolName;
    }
}
