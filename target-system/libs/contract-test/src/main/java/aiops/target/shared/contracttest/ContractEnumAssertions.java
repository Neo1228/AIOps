package aiops.target.shared.contracttest;

import static org.junit.jupiter.api.Assertions.assertEquals;

import java.util.Arrays;
import java.util.List;

/** Java enum 상수와 계약 enum 값의 순서·구성 일치 검증. */
public final class ContractEnumAssertions {

    private ContractEnumAssertions() {}

    public static void assertEnumMatchesContract(
            Class<? extends Enum<?>> enumType, String contractFile, String schemaName) {
        List<String> javaValues =
                Arrays.stream(enumType.getEnumConstants()).map(Enum::name).toList();
        List<String> contractValues = ContractSchemas.load(contractFile).enumValues(schemaName);
        assertEquals(
                contractValues,
                javaValues,
                () -> enumType.getSimpleName() + " must match " + contractFile + "#/components/schemas/" + schemaName);
    }

    /** 스키마 속성에 인라인 정의된 enum과 Java enum의 순서·구성 일치 검증. */
    public static void assertPropertyEnumMatchesContract(
            Class<? extends Enum<?>> enumType, String contractFile, String schemaName, String propertyName) {
        List<String> javaValues =
                Arrays.stream(enumType.getEnumConstants()).map(Enum::name).toList();
        List<String> contractValues = ContractSchemas.load(contractFile).propertyEnumValues(schemaName, propertyName);
        assertEquals(
                contractValues,
                javaValues,
                () -> enumType.getSimpleName() + " must match " + contractFile + "#/components/schemas/" + schemaName
                        + "/properties/" + propertyName);
    }
}
