package aiops.target.toolruntime.tool.api;

import com.fasterxml.jackson.annotation.JsonProperty;
import java.util.List;

/** 계약 {@code listTools} 200 응답. */
public record ToolListResponse(@JsonProperty("items") List<ToolDefinitionResponse> items) {}
