package aiops.target.toolruntime.mcp.client;

import static org.assertj.core.api.Assertions.assertThat;

import java.net.URI;
import java.time.Duration;
import org.junit.jupiter.api.Test;

class McpClientPropertiesTests {

    @Test
    void keepsOptionalAuthorizationAndDefaultPrefix() {
        McpClientProperties properties = new McpClientProperties(
                "catalog", URI.create("http://localhost:8091/mcp"), null, Duration.ofSeconds(1), false, "Bearer t");

        assertThat(properties.toolPrefix()).isEqualTo("mcp_catalog_");
        assertThat(properties.authorization()).isEqualTo("Bearer t");
    }

    @Test
    void omitsBlankAuthorization() {
        McpClientProperties properties = new McpClientProperties(
                "catalog", URI.create("http://localhost:8091/mcp"), "mcp_", Duration.ofSeconds(1), true, " ");

        assertThat(properties.authorization()).isNull();
    }
}
