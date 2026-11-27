package aiops.target.toolruntime.calculator.infrastructure;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import aiops.target.toolruntime.tool.domain.InvalidToolInputException;
import java.util.Map;
import org.junit.jupiter.api.Test;

class CalculatorToolTests {

    private final CalculatorTool tool = new CalculatorTool();

    @Test
    void returnsResultAsPlainDecimalString() {
        Map<String, Object> output = tool.execute(tool.inputSchema().validate(Map.of("expression", "(12.5 + 7) * 4")));

        assertThat(output).containsExactly(Map.entry("expression", "(12.5 + 7) * 4"), Map.entry("result", "78"));
    }

    @Test
    void schemaRejectsExpressionLongerThanParserLimit() {
        assertThatThrownBy(() -> tool.inputSchema().validate(Map.of("expression", "1".repeat(257))))
                .isInstanceOf(InvalidToolInputException.class)
                .hasMessage("arguments.expression: length must be between 1 and 256 characters");
    }
}
