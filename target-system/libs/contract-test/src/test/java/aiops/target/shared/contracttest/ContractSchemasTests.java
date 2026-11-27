package aiops.target.shared.contracttest;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import java.nio.file.Files;
import java.nio.file.Path;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

class ContractSchemasTests {

    @Test
    void readsEnumValuesFromRepositoryContract() {
        assertThat(ContractSchemas.load("common.yaml").enumValues("ErrorCategory"))
                .containsExactly("POLICY_REJECTION", "SYSTEM_FAILURE");
    }

    @Test
    void rejectsUnknownSchema() {
        ContractSchemas schemas = ContractSchemas.load("common.yaml");
        assertThatThrownBy(() -> schemas.enumValues("NoSuchSchema")).isInstanceOf(IllegalArgumentException.class);
    }

    @Test
    void readsInlinePropertyEnumValues() {
        assertThat(ContractSchemas.load("llm-gateway.openapi.yaml")
                        .propertyEnumValues("ModelInvocation", "finish_reason"))
                .containsExactly("STOP", "TOOL_CALLS", "LENGTH");
    }

    @Test
    void rejectsPropertyWithoutEnum() {
        ContractSchemas schemas = ContractSchemas.load("llm-gateway.openapi.yaml");
        assertThatThrownBy(() -> schemas.propertyEnumValues("ModelInvocation", "model"))
                .isInstanceOf(IllegalArgumentException.class);
    }

    @Test
    void locatesContractInAncestorDirectory(@TempDir Path root) throws Exception {
        Path contract = root.resolve("contracts/http/x.yaml");
        Files.createDirectories(contract.getParent());
        Files.writeString(contract, "components: {}");
        Path nested = Files.createDirectories(root.resolve("a/b"));
        assertThat(ContractSchemas.locate(nested, "x.yaml")).isEqualTo(contract);
    }

    @Test
    void failsWhenContractIsMissing(@TempDir Path root) {
        assertThatThrownBy(() -> ContractSchemas.locate(root, "missing.yaml"))
                .isInstanceOf(IllegalStateException.class);
    }
}
