package aiops.target.toolruntime.tool.domain;

import java.time.Duration;
import java.util.ArrayList;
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

    private final List<Tool> localTools;
    private final Duration defaultTimeout;
    private final Map<ToolName, Duration> timeouts;
    private volatile Map<ToolName, RegisteredTool> tools;

    public ToolRegistry(List<Tool> tools, Duration defaultTimeout, Map<ToolName, Duration> timeouts) {
        Objects.requireNonNull(defaultTimeout, "defaultTimeout must not be null");
        this.localTools = List.copyOf(tools);
        this.defaultTimeout = defaultTimeout;
        this.timeouts = Map.copyOf(timeouts);
        for (ToolName name : timeouts.keySet()) {
            if (localTools.stream().noneMatch(tool -> tool.name().equals(name))) {
                throw new IllegalArgumentException("timeout configured for unregistered tool: " + name);
            }
        }
        this.tools = build(List.of());
    }

    /** 원격 MCP 툴 목록 교체. 원격 목록은 이미 관측 장식이 적용된 상태여야 한다. */
    public synchronized void replaceRemote(List<Tool> remoteTools) {
        this.tools = build(remoteTools);
    }

    private Map<ToolName, RegisteredTool> build(List<Tool> remoteTools) {
        Map<ToolName, RegisteredTool> registered = new TreeMap<>();
        List<Tool> all = new ArrayList<>(localTools);
        all.addAll(remoteTools);
        for (Tool tool : all) {
            Duration timeout = timeouts.getOrDefault(tool.name(), defaultTimeout);
            ToolDefinition definition =
                    new ToolDefinition(tool.name(), tool.description(), tool.inputSchema(), timeout);
            if (registered.put(tool.name(), new RegisteredTool(definition, tool)) != null) {
                throw new IllegalArgumentException("duplicate tool name: " + tool.name());
            }
        }
        return Collections.unmodifiableMap(registered);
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
