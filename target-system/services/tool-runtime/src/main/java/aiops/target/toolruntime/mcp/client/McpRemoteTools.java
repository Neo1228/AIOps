package aiops.target.toolruntime.mcp.client;

import aiops.target.toolruntime.tool.domain.InputProperty;
import aiops.target.toolruntime.tool.domain.InputSchema;
import aiops.target.toolruntime.tool.domain.Tool;
import aiops.target.toolruntime.tool.domain.ToolName;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.ConcurrentMap;
import java.util.concurrent.Executor;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import tools.jackson.databind.ObjectMapper;

/**
 * 설정된 외부 MCP 서버에서 툴을 발견해 로컬 레지스트리용 {@link Tool} 목록으로 변환한다.
 *
 * <p>지원 범위: 최상위 {@code object} 스키마의 {@code string}·{@code integer} 속성. 중첩 객체·배열 등은 해당 툴을 건너뛴다.
 * 기본은 실패 허용(fail-open)이며 {@code required=true} 서버만 기동 실패로 처리한다.
 */
public final class McpRemoteTools {

    private static final Logger log = LoggerFactory.getLogger(McpRemoteTools.class);
    private static final int MAX_TOOL_NAME = 64;
    private static final int DEFAULT_STRING_MAX = 10_000;
    private static final long DEFAULT_INTEGER_MIN = -1_000_000_000L;
    private static final long DEFAULT_INTEGER_MAX = 1_000_000_000L;

    private final List<McpClientProperties> clients;
    private final ObjectMapper mapper;
    private final Executor discoveryExecutor;
    private final ConcurrentMap<String, McpClient> connections = new ConcurrentHashMap<>();

    public McpRemoteTools(List<McpClientProperties> clients, ObjectMapper mapper) {
        this(clients, mapper, Runnable::run);
    }

    public McpRemoteTools(List<McpClientProperties> clients, ObjectMapper mapper, Executor discoveryExecutor) {
        this.clients = List.copyOf(clients);
        this.mapper = mapper;
        this.discoveryExecutor = discoveryExecutor;
    }

    /** 서버별 발견을 병렬 실행하고 설정 순서대로 병합한다. 필수 서버 실패만 예외. */
    public List<Tool> discover() {
        List<CompletableFuture<Discovery>> futures = clients.stream()
                .map(properties -> CompletableFuture.supplyAsync(() -> discoverOne(properties), discoveryExecutor))
                .toList();
        List<Tool> tools = new ArrayList<>();
        Set<String> names = new HashSet<>();
        for (int index = 0; index < clients.size(); index++) {
            McpClientProperties properties = clients.get(index);
            Discovery discovery = futures.get(index).join();
            if (discovery.failure() != null) {
                if (properties.required()) {
                    throw new IllegalStateException(
                            "required MCP client failed: " + properties.name(), discovery.failure());
                }
                log.warn(
                        "mcp client unavailable name={} url={}",
                        properties.name(),
                        properties.url(),
                        discovery.failure());
                continue;
            }
            for (Tool tool : discovery.tools()) {
                if (!names.add(tool.name().value())) {
                    throw new IllegalStateException("duplicate MCP tool name: " + tool.name());
                }
                tools.add(tool);
            }
        }
        return tools;
    }

    private Discovery discoverOne(McpClientProperties properties) {
        McpClient client = connections.computeIfAbsent(
                properties.name(),
                name -> new McpClient(properties.url(), properties.timeout(), mapper, properties.authorization()));
        try {
            client.initialize();
            List<Tool> tools = new ArrayList<>();
            for (Map<String, Object> remote : client.listTools()) {
                Tool tool = toTool(properties, client, remote);
                if (tool != null) {
                    tools.add(tool);
                }
            }
            return new Discovery(tools, null);
        } catch (RuntimeException e) {
            return new Discovery(List.of(), e);
        }
    }

    private record Discovery(List<Tool> tools, RuntimeException failure) {}

    private Tool toTool(McpClientProperties properties, McpClient client, Map<String, Object> remote) {
        Object remoteName = remote.get("name");
        if (!(remoteName instanceof String name) || name.isBlank()) {
            log.warn("mcp tool without name server={}", properties.name());
            return null;
        }
        String localName = localName(properties.toolPrefix(), name);
        try {
            InputSchema schema = inputSchema(remote.get("inputSchema"));
            if (schema == null) {
                log.warn("mcp tool schema unsupported server={} tool={}", properties.name(), name);
                return null;
            }
            String description = remote.get("description") instanceof String text ? text : "";
            return new McpRemoteTool(new ToolName(localName), name, description, schema, client);
        } catch (RuntimeException e) {
            log.warn("mcp tool skipped server={} tool={}", properties.name(), name, e);
            return null;
        }
    }

    static String localName(String prefix, String remoteName) {
        String sanitized = (prefix + remoteName).toLowerCase().replaceAll("[^a-z0-9_-]", "_");
        return sanitized.length() <= MAX_TOOL_NAME ? sanitized : sanitized.substring(0, MAX_TOOL_NAME);
    }

    @SuppressWarnings("unchecked")
    private static InputSchema inputSchema(Object value) {
        if (value == null) {
            return InputSchema.of();
        }
        if (!(value instanceof Map<?, ?> schema)) {
            return null;
        }
        Object type = schema.get("type");
        if (type != null && !"object".equals(type)) {
            return null;
        }
        Object rawProperties = schema.get("properties");
        if (rawProperties == null) {
            return InputSchema.of();
        }
        if (!(rawProperties instanceof Map<?, ?> properties)) {
            return null;
        }
        Set<String> required = new HashSet<>();
        if (schema.get("required") instanceof List<?> list) {
            for (Object item : list) {
                if (item instanceof String name) {
                    required.add(name);
                }
            }
        }
        List<InputProperty> mapped = properties(properties, required);
        return mapped == null ? null : new InputSchema(mapped);
    }

    private static List<InputProperty> properties(Map<?, ?> properties, Set<String> required) {
        List<InputProperty> mapped = new ArrayList<>();
        for (Map.Entry<?, ?> entry : properties.entrySet()) {
            if (!(entry.getKey() instanceof String name) || !(entry.getValue() instanceof Map<?, ?> property)) {
                return null;
            }
            @SuppressWarnings("unchecked")
            InputProperty input = property(name, (Map<String, Object>) property, required.contains(name));
            if (input == null) {
                return null;
            }
            mapped.add(input);
        }
        return mapped;
    }

    private static InputProperty property(String name, Map<String, Object> property, boolean required) {
        Object type = property.get("type");
        String description = property.get("description") instanceof String text ? text : "";
        Object defaultValue = property.get("default");
        if ("string".equals(type)) {
            long min = number(property.get("minLength"), 0);
            long max = number(property.get("maxLength"), DEFAULT_STRING_MAX);
            String fallback = defaultValue instanceof String text ? text : null;
            if (required) {
                return InputProperty.requiredString(name, description, (int) min, (int) max);
            }
            return InputProperty.optionalString(name, description, (int) min, (int) max, fallback);
        }
        if ("integer".equals(type)) {
            long min = number(property.get("minimum"), DEFAULT_INTEGER_MIN);
            long max = number(property.get("maximum"), DEFAULT_INTEGER_MAX);
            long fallback = defaultValue instanceof Number value ? value.longValue() : 0;
            return new InputProperty(
                    name,
                    aiops.target.toolruntime.tool.domain.InputType.INTEGER,
                    description,
                    required,
                    min,
                    max,
                    required ? null : fallback);
        }
        if ("number".equals(type)) {
            Double min = decimal(property.get("minimum"));
            Double max = decimal(property.get("maximum"));
            Double fallback = defaultValue instanceof Number value ? value.doubleValue() : null;
            return required
                    ? InputProperty.requiredNumber(name, description, min, max)
                    : InputProperty.optionalNumber(name, description, min, max, fallback);
        }
        if ("boolean".equals(type)) {
            boolean fallback = defaultValue instanceof Boolean value && value;
            return required
                    ? InputProperty.requiredBoolean(name, description)
                    : InputProperty.optionalBoolean(name, description, fallback);
        }
        if ("array".equals(type)) {
            if (!(property.get("items") instanceof Map<?, ?> items)) {
                return null;
            }
            int min = (int) number(property.get("minItems"), 0);
            int max = (int) number(property.get("maxItems"), 1_000);
            aiops.target.toolruntime.tool.domain.InputType itemType = primitiveType(items.get("type"));
            if (itemType != null) {
                if (required) {
                    return InputProperty.requiredArray(name, description, itemType, min, max);
                }
                List<?> fallback = defaultValue instanceof List<?> list ? list : null;
                return InputProperty.optionalArray(name, description, itemType, min, max, fallback);
            }
            if ("object".equals(items.get("type"))) {
                List<InputProperty> itemProperties = objectProperties(items);
                if (itemProperties == null) {
                    return null;
                }
                if (required) {
                    return InputProperty.requiredObjectArray(name, description, itemProperties, min, max);
                }
                List<?> fallback = defaultValue instanceof List<?> list ? list : null;
                return InputProperty.optionalObjectArray(name, description, itemProperties, min, max, fallback);
            }
            return null;
        }
        if ("object".equals(type)) {
            List<InputProperty> nestedProperties = objectProperties(property);
            if (nestedProperties == null) {
                return null;
            }
            return required
                    ? InputProperty.requiredObject(name, description, nestedProperties)
                    : InputProperty.optionalObject(name, description, nestedProperties, defaultValue);
        }
        return null;
    }

    private static List<InputProperty> objectProperties(Map<?, ?> schema) {
        Object rawProperties = schema.get("properties");
        if (rawProperties != null && !(rawProperties instanceof Map<?, ?>)) {
            return null;
        }
        Set<String> nestedRequired = new HashSet<>();
        if (schema.get("required") instanceof List<?> list) {
            for (Object item : list) {
                if (item instanceof String requiredName) {
                    nestedRequired.add(requiredName);
                }
            }
        }
        Map<?, ?> nested = rawProperties instanceof Map<?, ?> map ? map : Map.of();
        return properties(nested, nestedRequired);
    }

    private static aiops.target.toolruntime.tool.domain.InputType primitiveType(Object type) {
        if ("string".equals(type)) {
            return aiops.target.toolruntime.tool.domain.InputType.STRING;
        }
        if ("integer".equals(type)) {
            return aiops.target.toolruntime.tool.domain.InputType.INTEGER;
        }
        if ("number".equals(type)) {
            return aiops.target.toolruntime.tool.domain.InputType.NUMBER;
        }
        if ("boolean".equals(type)) {
            return aiops.target.toolruntime.tool.domain.InputType.BOOLEAN;
        }
        return null;
    }

    private static long number(Object value, long fallback) {
        return value instanceof Number number ? number.longValue() : fallback;
    }

    private static Double decimal(Object value) {
        return value instanceof Number number ? number.doubleValue() : null;
    }
}
