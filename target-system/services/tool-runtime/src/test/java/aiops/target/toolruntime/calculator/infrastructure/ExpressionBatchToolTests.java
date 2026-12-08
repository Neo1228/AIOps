package aiops.target.toolruntime.calculator.infrastructure;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import aiops.target.toolruntime.tool.domain.InvalidToolInputException;
import java.util.List;
import java.util.Map;
import org.junit.jupiter.api.Test;

class ExpressionBatchToolTests {

    private final ExpressionBatchTool tool = new ExpressionBatchTool();

    @Test
    void evaluatesEveryExpressionAndKeepsItemErrors() {
        Map<String, Object> result = tool.execute(tool.inputSchema()
                .validate(Map.of(
                        "expressions",
                        List.of(
                                Map.of("expression", "1 + 2", "label", "sum"),
                                Map.of("expression", "1 / 0", "label", "bad"),
                                Map.of("expression", "2 * 3")))));

        assertThat(result).containsEntry("succeeded", 2).containsEntry("failed", 1);
        assertThat(result.get("results").toString())
                .contains("label=sum")
                .contains("result=3")
                .contains("label=bad")
                .contains("divides by zero")
                .contains("result=6");
    }

    @Test
    void appliesEmptyLabelDefault() {
        Map<String, Object> result =
                tool.execute(tool.inputSchema().validate(Map.of("expressions", List.of(Map.of("expression", "7")))));

        assertThat(result.get("results").toString()).contains("label=").contains("result=7");
    }

    @Test
    void rejectsExpressionCountAndShape() {
        assertThatThrownBy(() -> tool.inputSchema().validate(Map.of("expressions", List.of())))
                .hasMessageContaining("must contain between 1 and 20 items");
        assertThatThrownBy(() -> tool.inputSchema()
                        .validate(Map.of(
                                "expressions",
                                java.util.stream.IntStream.range(0, 21)
                                        .mapToObj(i -> Map.of("expression", "1"))
                                        .toList())))
                .hasMessageContaining("must contain between 1 and 20 items");
        assertThatThrownBy(() -> tool.inputSchema().validate(Map.of("expressions", List.of("1+1"))))
                .hasMessage("arguments.expressions[0]: must be an object");
    }

    @Test
    void exposesObjectArrayJsonSchema() {
        assertThat(tool.inputSchema().toJsonSchema().get("properties").toString())
                .contains("expressions")
                .contains("items")
                .contains("expression")
                .contains("label");
    }

    @Test
    void invalidExpressionDoesNotHideSchemaErrors() {
        assertThatThrownBy(() -> tool.inputSchema().validate(Map.of("expressions", List.of(Map.of("expression", "")))))
                .isInstanceOf(InvalidToolInputException.class)
                .hasMessageContaining("length must be between 1 and");
    }
}
