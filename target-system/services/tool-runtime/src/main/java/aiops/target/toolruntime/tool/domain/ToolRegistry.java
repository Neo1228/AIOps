package aiops.target.toolruntime.tool.domain;

import aiops.target.shared.kernel.ToolName;
import java.time.Duration;
import java.util.Collections;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.TreeMap;

/**
 * 툴 레지스트리 = 허용 목록. 등록 툴만 조회·실행 대상, 미등록 이름은 {@link ToolNotFoundException}.
 *
 * <p>툴별 timeout: 개별 설정 우선, 없으면 기본값. 미등록 툴의 timeout 설정은 오타로 보고 생성 시 거부.
 */
public final class ToolRegistry {

    private final Map<ToolName, RegisteredTool> tools;

    public ToolRegistry(List<Tool> tools, Duration defaultTimeout, Map<ToolName, Duration> timeouts) {
        Objects.requireNonNull(defaultTimeout, "defaultTimeout must not be null");
        Map<ToolName, RegisteredTool> registered = new TreeMap<>();
        for (Tool tool : tools) {
            Duration timeout = timeouts.getOrDefault(tool.name(), defaultTimeout);
            ToolDefinition definition =
                    new ToolDefinition(tool.name(), tool.description(), tool.inputSchema(), timeout);
            if (registered.put(tool.name(), new RegisteredTool(definition, tool)) != null) {
                throw new IllegalArgumentException("duplicate tool name: " + tool.name());
            }
        }
        for (ToolName name : timeouts.keySet()) {
            if (!registered.containsKey(name)) {
                throw new IllegalArgumentException("timeout configured for unregistered tool: " + name);
            }
        }
        this.tools = Collections.unmodifiableMap(registered);
    }

    /** 등록 툴 정의 목록 (이름 오름차순). */
    public List<ToolDefinition> listTools() {
        return tools.values().stream().map(RegisteredTool::definition).toList();
    }

    /** 등록 툴 조회. 미등록 시 {@link ToolNotFoundException}. */
    public RegisteredTool getTool(ToolName name) {
        RegisteredTool tool = tools.get(name);
        if (tool == null) {
            throw new ToolNotFoundException(name);
        }
        return tool;
    }
}
