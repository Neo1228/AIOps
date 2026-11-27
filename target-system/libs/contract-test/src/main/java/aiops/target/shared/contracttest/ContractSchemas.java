package aiops.target.shared.contracttest;

import java.io.IOException;
import java.io.InputStream;
import java.io.UncheckedIOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;
import java.util.Map;
import org.yaml.snakeyaml.LoaderOptions;
import org.yaml.snakeyaml.Yaml;
import org.yaml.snakeyaml.constructor.SafeConstructor;

/** OpenAPI 계약 파일의 components.schemas 조회. 계약 위치: 저장소 루트의 contracts/http. */
public final class ContractSchemas {

    private static final Path HTTP_CONTRACTS = Path.of("contracts", "http");

    private final Map<String, Object> schemas;

    private ContractSchemas(Map<String, Object> schemas) {
        this.schemas = schemas;
    }

    /** 현재 작업 디렉터리에서 상위로 올라가며 contracts/http/{fileName}을 찾아 읽음. */
    public static ContractSchemas load(String fileName) {
        Path file = locate(Path.of("").toAbsolutePath(), fileName);
        try (InputStream in = Files.newInputStream(file)) {
            Object root = new Yaml(new SafeConstructor(new LoaderOptions())).load(in);
            Map<String, Object> components = child(asMap(root, file), "components", file);
            return new ContractSchemas(child(components, "schemas", file));
        } catch (IOException e) {
            throw new UncheckedIOException(e);
        }
    }

    /** 이름이 schemaName인 문자열 enum 스키마의 값 목록. */
    public List<String> enumValues(String schemaName) {
        Object schema = schemas.get(schemaName);
        if (!(schema instanceof Map<?, ?> map) || !(map.get("enum") instanceof List<?> values)) {
            throw new IllegalArgumentException("enum schema not found: " + schemaName);
        }
        return values.stream().map(String::valueOf).toList();
    }

    /** 스키마 schemaName의 속성 propertyName에 인라인 정의된 문자열 enum 값 목록. */
    public List<String> propertyEnumValues(String schemaName, String propertyName) {
        Object schema = schemas.get(schemaName);
        if (schema instanceof Map<?, ?> map
                && map.get("properties") instanceof Map<?, ?> properties
                && properties.get(propertyName) instanceof Map<?, ?> property
                && property.get("enum") instanceof List<?> values) {
            return values.stream().map(String::valueOf).toList();
        }
        throw new IllegalArgumentException("enum property not found: " + schemaName + "." + propertyName);
    }

    static Path locate(Path start, String fileName) {
        for (Path dir = start; dir != null; dir = dir.getParent()) {
            Path candidate = dir.resolve(HTTP_CONTRACTS).resolve(fileName);
            if (Files.isRegularFile(candidate)) {
                return candidate;
            }
        }
        throw new IllegalStateException(HTTP_CONTRACTS.resolve(fileName) + " not found above " + start);
    }

    @SuppressWarnings("unchecked")
    private static Map<String, Object> asMap(Object value, Path file) {
        if (value instanceof Map<?, ?>) {
            return (Map<String, Object>) value;
        }
        throw new IllegalStateException("unexpected contract structure: " + file);
    }

    private static Map<String, Object> child(Map<String, Object> parent, String key, Path file) {
        return asMap(parent.get(key), file);
    }
}
