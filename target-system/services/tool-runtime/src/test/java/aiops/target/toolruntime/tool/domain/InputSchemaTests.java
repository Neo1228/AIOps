package aiops.target.toolruntime.tool.domain;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import aiops.target.shared.kernel.InvalidToolInputException;
import java.math.BigDecimal;
import java.math.BigInteger;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import org.junit.jupiter.api.Test;

class InputSchemaTests {

    private final InputSchema schema = InputSchema.of(
            InputProperty.requiredString("query", "search query", 1, 5),
            InputProperty.optionalInteger("top_k", "result count", 1, 10, 3),
            InputProperty.optionalString("timezone", "IANA time zone", 1, 64, "UTC"));

    @Test
    void appliesDefaultsForOmittedOptionalProperties() {
        ToolArguments arguments = schema.validate(Map.of("query", "quota"));

        assertThat(arguments.string("query")).isEqualTo("quota");
        assertThat(arguments.integer("top_k")).isEqualTo(3L);
        assertThat(arguments.string("timezone")).isEqualTo("UTC");
    }

    @Test
    void acceptsIntegralNumbersOfAnyJsonRepresentation() {
        for (Object topK : List.of(4, 4L, BigInteger.valueOf(4), 4.0d, new BigDecimal("4.00"))) {
            assertThat(schema.validate(Map.of("query", "q", "top_k", topK)).integer("top_k"))
                    .isEqualTo(4L);
        }
    }

    @Test
    void rejectsMissingRequiredProperty() {
        assertThatThrownBy(() -> schema.validate(Map.of("top_k", 1)))
                .isInstanceOf(InvalidToolInputException.class)
                .hasMessage("arguments.query: is required");
    }

    @Test
    void rejectsUnknownProperty() {
        assertThatThrownBy(() -> schema.validate(Map.of("query", "q", "limit", 1)))
                .isInstanceOf(InvalidToolInputException.class)
                .hasMessage("arguments.limit: is not allowed");
    }

    @Test
    void rejectsWrongTypes() {
        Map<String, Object> nullQuery = new HashMap<>();
        nullQuery.put("query", null);

        assertThatThrownBy(() -> schema.validate(Map.of("query", 12))).hasMessage("arguments.query: must be a string");
        assertThatThrownBy(() -> schema.validate(nullQuery)).hasMessage("arguments.query: must be a string");
        assertThatThrownBy(() -> schema.validate(Map.of("query", "q", "top_k", "3")))
                .hasMessage("arguments.top_k: must be an integer");
        assertThatThrownBy(() -> schema.validate(Map.of("query", "q", "top_k", 2.5d)))
                .hasMessage("arguments.top_k: must be an integer");
        assertThatThrownBy(() -> schema.validate(Map.of("query", "q", "top_k", true)))
                .hasMessage("arguments.top_k: must be an integer");
        assertThatThrownBy(() -> schema.validate(null)).hasMessage("arguments: must be an object");
    }

    @Test
    void rejectsValuesOutsideBounds() {
        assertThatThrownBy(() -> schema.validate(Map.of("query", "")))
                .hasMessage("arguments.query: length must be between 1 and 5 characters");
        assertThatThrownBy(() -> schema.validate(Map.of("query", "abcdef")))
                .hasMessage("arguments.query: length must be between 1 and 5 characters");
        assertThatThrownBy(() -> schema.validate(Map.of("query", "q", "top_k", 0)))
                .hasMessage("arguments.top_k: must be between 1 and 10");
        assertThatThrownBy(() -> schema.validate(Map.of("query", "q", "top_k", new BigInteger("99999999999999999999"))))
                .hasMessage("arguments.top_k: must be between 1 and 10");
    }

    @Test
    void countsStringLengthInCodePoints() {
        String fiveEmoji = "\uD83D\uDE00".repeat(5);

        assertThat(schema.validate(Map.of("query", fiveEmoji)).string("query")).isEqualTo(fiveEmoji);
    }

    @Test
    void rendersJsonSchemaWithoutAdditionalProperties() {
        Map<String, Object> jsonSchema = schema.toJsonSchema();

        assertThat(jsonSchema)
                .containsEntry("type", "object")
                .containsEntry("required", List.of("query"))
                .containsEntry("additionalProperties", false);
        assertThat(jsonSchema.get("properties"))
                .isEqualTo(Map.of(
                        "query",
                        Map.of("type", "string", "description", "search query", "minLength", 1L, "maxLength", 5L),
                        "top_k",
                        Map.of(
                                "type",
                                "integer",
                                "description",
                                "result count",
                                "minimum",
                                1L,
                                "maximum",
                                10L,
                                "default",
                                3L),
                        "timezone",
                        Map.of(
                                "type",
                                "string",
                                "description",
                                "IANA time zone",
                                "minLength",
                                1L,
                                "maxLength",
                                64L,
                                "default",
                                "UTC")));
    }

    @Test
    void rejectsDuplicatePropertyNames() {
        assertThatThrownBy(() -> InputSchema.of(
                        InputProperty.requiredString("q", "a", 1, 2), InputProperty.requiredString("q", "b", 1, 2)))
                .isInstanceOf(IllegalArgumentException.class);
    }
}
