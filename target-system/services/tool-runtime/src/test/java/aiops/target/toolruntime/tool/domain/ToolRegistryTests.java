package aiops.target.toolruntime.tool.domain;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.assertj.core.groups.Tuple.tuple;

import java.time.Duration;
import java.util.List;
import java.util.Map;
import org.junit.jupiter.api.Test;

class ToolRegistryTests {

    private static final Duration DEFAULT_TIMEOUT = Duration.ofSeconds(1);

    private final Tool echo = new FixedOutputTool("echo", Map.of("ok", true));
    private final Tool alpha = new FixedOutputTool("alpha", Map.of());

    @Test
    void listsDefinitionsSortedByNameWithResolvedTimeouts() {
        ToolRegistry registry = new ToolRegistry(
                List.of(echo, alpha), DEFAULT_TIMEOUT, Map.of(new ToolName("echo"), Duration.ofMillis(250)));

        assertThat(registry.listTools())
                .extracting(ToolDefinition::name, ToolDefinition::timeout)
                .containsExactly(
                        tuple(new ToolName("alpha"), DEFAULT_TIMEOUT),
                        tuple(new ToolName("echo"), Duration.ofMillis(250)));
    }

    @Test
    void returnsRegisteredTool() {
        ToolRegistry registry = new ToolRegistry(List.of(echo), DEFAULT_TIMEOUT, Map.of());

        assertThat(registry.getTool(new ToolName("echo")).tool()).isSameAs(echo);
    }

    @Test
    void replacesRemoteToolsWithoutLosingLocalTools() {
        ToolRegistry registry = new ToolRegistry(List.of(echo), DEFAULT_TIMEOUT, Map.of());
        Tool remote = new FixedOutputTool("remote_echo", Map.of("ok", true));

        registry.replaceRemote(List.of(remote));

        assertThat(registry.getTool(new ToolName("echo")).tool()).isSameAs(echo);
        assertThat(registry.getTool(new ToolName("remote_echo")).tool()).isSameAs(remote);

        registry.replaceRemote(List.of());

        assertThat(registry.listTools()).extracting(ToolDefinition::name).containsExactly(new ToolName("echo"));
    }

    @Test
    void rejectsToolOutsideAllowlist() {
        ToolRegistry registry = new ToolRegistry(List.of(echo), DEFAULT_TIMEOUT, Map.of());

        assertThatThrownBy(() -> registry.getTool(new ToolName("shell_exec")))
                .isInstanceOf(ToolNotFoundException.class)
                .hasMessage("tool is not registered: shell_exec");
    }

    @Test
    void rejectsDuplicateNamesAndTimeoutsForUnregisteredTools() {
        assertThatThrownBy(() -> new ToolRegistry(List.of(echo, echo), DEFAULT_TIMEOUT, Map.of()))
                .isInstanceOf(IllegalArgumentException.class);
        assertThatThrownBy(() -> new ToolRegistry(
                        List.of(echo), DEFAULT_TIMEOUT, Map.of(new ToolName("ech0"), Duration.ofSeconds(1))))
                .isInstanceOf(IllegalArgumentException.class)
                .hasMessageContaining("ech0");
    }

    @Test
    void rejectsNonPositiveTimeout() {
        assertThatThrownBy(() -> new ToolRegistry(List.of(echo), Duration.ZERO, Map.of()))
                .isInstanceOf(IllegalArgumentException.class);
    }

    @Test
    void toolNameFollowsContractPattern() {
        assertThat(new ToolName("knowledge_search").value()).isEqualTo("knowledge_search");
        for (String invalid : new String[] {"", "Calculator", "rm -rf", "a".repeat(65), "tool.name"}) {
            assertThatThrownBy(() -> new ToolName(invalid)).isInstanceOf(IllegalArgumentException.class);
        }
    }

    /** 정해진 결과를 돌려주는 툴 (테스트 대역). */
    record FixedOutputTool(String rawName, Map<String, Object> output) implements Tool {

        @Override
        public ToolName name() {
            return new ToolName(rawName);
        }

        @Override
        public String description() {
            return rawName;
        }

        @Override
        public InputSchema inputSchema() {
            return InputSchema.of();
        }

        @Override
        public Map<String, Object> execute(ToolArguments arguments) {
            return output;
        }
    }
}
