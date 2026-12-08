package aiops.target.toolruntime.tool.domain;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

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
    void validatesNumberAndBooleanProperties() {
        InputSchema extended = InputSchema.of(
                InputProperty.requiredNumber("ratio", "ratio", 0.0, 1.0),
                InputProperty.optionalBoolean("enabled", "enabled", true));

        ToolArguments arguments = extended.validate(Map.of("ratio", 0.25));

        assertThat(arguments.number("ratio")).isEqualTo(0.25);
        assertThat(arguments.booleanValue("enabled")).isTrue();
        assertThat(extended.validate(Map.of("ratio", 1, "enabled", false)).booleanValue("enabled"))
                .isFalse();
        assertThat(extended.toJsonSchema().get("properties"))
                .asString()
                .contains("number")
                .contains("boolean")
                .contains("minimum")
                .contains("maximum");
    }

    @Test
    void rejectsInvalidNumberAndBooleanValues() {
        InputSchema extended = InputSchema.of(
                InputProperty.requiredNumber("ratio", "ratio", 0.0, 1.0),
                InputProperty.optionalBoolean("enabled", "enabled", true));

        assertThatThrownBy(() -> extended.validate(Map.of("ratio", "0.5")))
                .hasMessage("arguments.ratio: must be a number");
        assertThatThrownBy(() -> extended.validate(Map.of("ratio", 2.0)))
                .hasMessage("arguments.ratio: must be between 0.0 and 1.0");
        assertThatThrownBy(() -> extended.validate(Map.of("ratio", 0.5, "enabled", "true")))
                .hasMessage("arguments.enabled: must be a boolean");
    }

    @Test
    void validatesArrayAndNestedObjectProperties() {
        InputSchema extended = InputSchema.of(
                InputProperty.requiredArray("tags", "tags", InputType.STRING, 1, 3),
                InputProperty.requiredObject(
                        "meta", "meta", List.of(InputProperty.requiredString("name", "name", 1, 10))));

        ToolArguments arguments = extended.validate(Map.of("tags", List.of("a", "b"), "meta", Map.of("name", "x")));

        assertThat(arguments.asMap()).containsEntry("tags", List.of("a", "b"));
        assertThat(extended.toJsonSchema().get("properties").toString())
                .contains("array")
                .contains("items")
                .contains("object")
                .contains("properties");
        assertThatThrownBy(() -> extended.validate(Map.of("tags", List.of(), "meta", Map.of("name", "x"))))
                .hasMessageContaining("must contain between 1 and 3 items");
        assertThatThrownBy(() -> extended.validate(Map.of("tags", List.of("a"), "meta", Map.of())))
                .hasMessageContaining("arguments.meta.name: is required");
    }

    @Test
    void validatesObjectArraysWithNestedPropertiesAndDefaults() {
        InputSchema extended = InputSchema.of(InputProperty.requiredObjectArray(
                "items",
                "items",
                List.of(
                        InputProperty.requiredString("name", "name", 1, 10),
                        InputProperty.optionalInteger("count", "count", 1, 9, 2),
                        InputProperty.requiredArray("tags", "tags", InputType.STRING, 1, 3)),
                1,
                3));

        ToolArguments arguments = extended.validate(Map.of(
                "items",
                List.of(
                        Map.of("name", "first", "tags", List.of("a")),
                        Map.of("name", "second", "count", 5, "tags", List.of("b", "c")))));

        assertThat(arguments.asMap().toString())
                .contains("first")
                .contains("count=2")
                .contains("second")
                .contains("count=5");
        assertThat(extended.toJsonSchema().get("properties").toString())
                .contains("items")
                .contains("object")
                .contains("properties")
                .contains("minItems")
                .contains("maxItems");
    }

    @Test
    void rejectsInvalidObjectArrayItemsWithNestedPath() {
        InputSchema extended = InputSchema.of(InputProperty.requiredObjectArray(
                "items", "items", List.of(InputProperty.requiredString("name", "name", 1, 10)), 1, 3));

        assertThatThrownBy(() -> extended.validate(Map.of("items", List.of("x"))))
                .hasMessage("arguments.items[0]: must be an object");
        assertThatThrownBy(() -> extended.validate(Map.of("items", List.of(Map.of()))))
                .hasMessage("arguments.items[0].name: is required");
        assertThatThrownBy(() -> extended.validate(Map.of("items", List.of(Map.of("name", 1)))))
                .hasMessage("arguments.items[0].name: must be a string");
        assertThatThrownBy(() -> extended.validate(Map.of("items", List.of())))
                .hasMessageContaining("must contain between 1 and 3 items");
    }

    @Test
    void validatesObjectArrayInsideObject() {
        InputSchema extended = InputSchema.of(InputProperty.requiredObject(
                "group",
                "group",
                List.of(InputProperty.requiredObjectArray(
                        "rows", "rows", List.of(InputProperty.requiredString("label", "label", 1, 5)), 1, 2))));

        assertThat(extended.validate(Map.of("group", Map.of("rows", List.of(Map.of("label", "a")))))
                        .asMap()
                        .toString())
                .contains("label=a");
        assertThatThrownBy(() -> extended.validate(Map.of("group", Map.of("rows", List.of(Map.of())))))
                .hasMessage("arguments.group.rows[0].label: is required");
    }

    @Test
    void requiresExactlyOneArrayItemSchema() {
        assertThatThrownBy(() ->
                        new InputProperty("items", InputType.ARRAY, "items", true, 0, 1, null, null, null, null, null))
                .isInstanceOf(IllegalArgumentException.class)
                .hasMessageContaining("exactly one");
        assertThatThrownBy(() -> new InputProperty(
                        "items",
                        InputType.STRING,
                        "items",
                        true,
                        0,
                        1,
                        null,
                        null,
                        null,
                        null,
                        null,
                        List.of(InputProperty.requiredString("name", "name", 1, 5))))
                .isInstanceOf(IllegalArgumentException.class)
                .hasMessageContaining("only allowed for array");
    }

    @Test
    void rejectsDuplicatePropertyNames() {
        assertThatThrownBy(() -> InputSchema.of(
                        InputProperty.requiredString("q", "a", 1, 2), InputProperty.requiredString("q", "b", 1, 2)))
                .isInstanceOf(IllegalArgumentException.class);
    }
}
