package aiops.target.toolruntime.tool.domain;

import java.util.Objects;
import java.util.regex.Pattern;

/** 툴 이름. 계약 {@code ToolDefinition.tool_name} 형식 {@code ^[a-z0-9_\-]{1,64}$}. */
public record ToolName(String value) implements Comparable<ToolName> {

    private static final Pattern FORMAT = Pattern.compile("^[a-z0-9_\\-]{1,64}$");

    public ToolName {
        Objects.requireNonNull(value, "value must not be null");
        if (!FORMAT.matcher(value).matches()) {
            throw new IllegalArgumentException("tool name must match " + FORMAT.pattern());
        }
    }

    @Override
    public int compareTo(ToolName other) {
        return value.compareTo(other.value);
    }

    @Override
    public String toString() {
        return value;
    }
}
