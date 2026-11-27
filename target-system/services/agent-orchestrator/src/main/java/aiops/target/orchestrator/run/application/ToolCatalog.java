package aiops.target.orchestrator.run.application;

import aiops.target.orchestrator.run.domain.ModelTool;
import aiops.target.orchestrator.run.domain.PropagationContext;
import aiops.target.orchestrator.run.domain.ToolClient;
import aiops.target.orchestrator.run.domain.ToolDefinition;
import java.time.Duration;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.function.Function;
import java.util.stream.Collectors;

/**
 * 모델 제공 툴 목록: tool-runtime 등록 툴 정의 중 에이전트 허용 툴. 조회 성공 결과를 프로세스 메모리에 보관 (툴 정의는 tool-runtime
 * 이미지 고정).
 *
 * <p>허용 툴 중 보관 목록 밖 툴 존재 시 재조회, 재조회 뒤에도 미등록 툴은 제외.
 */
public class ToolCatalog {

    private final ToolClient tools;
    private volatile Map<String, ToolDefinition> definitions = Map.of();

    public ToolCatalog(ToolClient tools) {
        this.tools = Objects.requireNonNull(tools, "tools must not be null");
    }

    /**
     * 허용 툴의 모델 제공 정의. 허용 툴이 없으면 조회 없이 빈 목록.
     *
     * @throws aiops.target.orchestrator.run.domain.DownstreamFailedException 툴 목록 조회 실패
     * @throws aiops.target.orchestrator.run.domain.DownstreamRejectedException 툴 목록 조회 거절
     */
    public List<ModelTool> modelTools(List<String> allowedTools, PropagationContext context, Duration timeout) {
        if (allowedTools.isEmpty()) {
            return List.of();
        }
        Map<String, ToolDefinition> current = definitions;
        if (!current.keySet().containsAll(allowedTools)) {
            current = tools.listTools(context, timeout).stream()
                    .collect(Collectors.toUnmodifiableMap(
                            ToolDefinition::toolName, Function.identity(), (first, second) -> first));
            definitions = current;
        }
        Map<String, ToolDefinition> registered = current;
        return allowedTools.stream()
                .filter(registered::containsKey)
                .map(name -> {
                    ToolDefinition definition = registered.get(name);
                    return new ModelTool(name, definition.description(), definition.inputSchema());
                })
                .toList();
    }
}
