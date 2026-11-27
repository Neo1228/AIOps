package aiops.target.llmgateway.invocation.infrastructure;

import com.networknt.schema.Error;
import com.networknt.schema.InputFormat;
import com.networknt.schema.Schema;
import com.networknt.schema.SchemaRegistry;
import com.networknt.schema.SchemaRegistryConfig;
import com.networknt.schema.SpecificationVersion;
import java.io.IOException;
import java.io.InputStream;
import java.io.UncheckedIOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;

/** contracts/events/model-usage-recorded.v1.schema.json 검증기 (draft 2020-12, format 검사 포함). 저장소 루트 상위 탐색. */
final class ModelUsageRecordedSchema {

    private static final Path SCHEMA_FILE = Path.of("contracts", "events", "model-usage-recorded.v1.schema.json");

    private final Schema schema;

    ModelUsageRecordedSchema() {
        SchemaRegistry registry = SchemaRegistry.withDefaultDialect(
                SpecificationVersion.DRAFT_2020_12,
                builder -> builder.schemaRegistryConfig(SchemaRegistryConfig.builder()
                        .formatAssertionsEnabled(true)
                        .build()));
        try (InputStream in = Files.newInputStream(locate(Path.of("").toAbsolutePath()))) {
            schema = registry.getSchema(in, InputFormat.JSON);
        } catch (IOException e) {
            throw new UncheckedIOException(e);
        }
    }

    /** JSON 문서의 스키마 위반 목록. 빈 목록이면 적합. */
    List<String> violations(String json) {
        return schema.validate(json, InputFormat.JSON).stream()
                .map(Error::toString)
                .toList();
    }

    private static Path locate(Path start) {
        for (Path dir = start; dir != null; dir = dir.getParent()) {
            Path candidate = dir.resolve(SCHEMA_FILE);
            if (Files.isRegularFile(candidate)) {
                return candidate;
            }
        }
        throw new IllegalStateException(SCHEMA_FILE + " not found above " + start);
    }
}
