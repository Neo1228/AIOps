package aiops.target.toolruntime.calculator.infrastructure;

import aiops.target.toolruntime.calculator.domain.ArithmeticExpression;
import aiops.target.toolruntime.tool.domain.InputProperty;
import aiops.target.toolruntime.tool.domain.InputSchema;
import aiops.target.toolruntime.tool.domain.Tool;
import aiops.target.toolruntime.tool.domain.ToolArguments;
import aiops.target.toolruntime.tool.domain.ToolName;
import java.util.LinkedHashMap;
import java.util.Map;

/**
 * {@code calculator} 툴: 사칙연산·나머지·괄호·단항 부호·소수 산술식 계산.
 *
 * <p>결과 {@code result}는 10진 문자열(지수 표기·끝자리 0 제거). JSON 수 대신 문자열: 이진 부동소수 변환 오차 회피.
 */
public final class CalculatorTool implements Tool {

    public static final ToolName NAME = new ToolName("calculator");

    private static final InputSchema INPUT_SCHEMA = InputSchema.of(InputProperty.requiredString(
            "expression",
            "Arithmetic expression with + - * / %, parentheses, unary minus and decimals. Example: (12.5 + 7) * 3 % 4",
            1,
            ArithmeticExpression.MAX_LENGTH));

    @Override
    public ToolName name() {
        return NAME;
    }

    @Override
    public String description() {
        return "Evaluates any arithmetic expression exactly with decimal arithmetic (34 significant digits). "
                + "Use this for all arithmetic, including division by zero; never use knowledge_search for math.";
    }

    @Override
    public InputSchema inputSchema() {
        return INPUT_SCHEMA;
    }

    @Override
    public Map<String, Object> execute(ToolArguments arguments) {
        String expression = arguments.string("expression");
        String result =
                ArithmeticExpression.evaluate(expression).stripTrailingZeros().toPlainString();
        Map<String, Object> output = new LinkedHashMap<>();
        output.put("expression", expression);
        output.put("result", result);
        return output;
    }
}
