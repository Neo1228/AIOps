package aiops.target.toolruntime.calculator.infrastructure;

import aiops.target.toolruntime.calculator.domain.ArithmeticExpression;
import aiops.target.toolruntime.tool.domain.InputProperty;
import aiops.target.toolruntime.tool.domain.InputSchema;
import aiops.target.toolruntime.tool.domain.InvalidToolInputException;
import aiops.target.toolruntime.tool.domain.Tool;
import aiops.target.toolruntime.tool.domain.ToolArguments;
import aiops.target.toolruntime.tool.domain.ToolName;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/** {@code evaluate_expressions} 툴: 여러 산술식을 한 번에 계산하고 항목별 성공·실패를 반환. */
public final class ExpressionBatchTool implements Tool {

    public static final ToolName NAME = new ToolName("evaluate_expressions");
    public static final int MAX_EXPRESSIONS = 20;

    private static final InputSchema INPUT_SCHEMA = InputSchema.of(InputProperty.requiredObjectArray(
            "expressions",
            "Arithmetic expressions to evaluate. Each item has expression and optional label.",
            List.of(
                    InputProperty.requiredString(
                            "expression", "Arithmetic expression", 1, ArithmeticExpression.MAX_LENGTH),
                    InputProperty.optionalString("label", "Optional caller label", 0, 64, "")),
            1,
            MAX_EXPRESSIONS));

    @Override
    public ToolName name() {
        return NAME;
    }

    @Override
    public String description() {
        return "Evaluates up to " + MAX_EXPRESSIONS
                + " arithmetic expressions in one call. Returns one result per expression with an "
                + "optional label; a failed expression does not fail the other items.";
    }

    @Override
    public InputSchema inputSchema() {
        return INPUT_SCHEMA;
    }

    @Override
    public Map<String, Object> execute(ToolArguments arguments) {
        List<?> expressions = (List<?>) arguments.asMap().get("expressions");
        List<Map<String, Object>> results = new ArrayList<>(expressions.size());
        int failed = 0;
        for (Object value : expressions) {
            Map<?, ?> item = (Map<?, ?>) value;
            String expression = (String) item.get("expression");
            String label = (String) item.get("label");
            Map<String, Object> result = new LinkedHashMap<>();
            result.put("label", label);
            result.put("expression", expression);
            try {
                result.put(
                        "result",
                        ArithmeticExpression.evaluate(expression)
                                .stripTrailingZeros()
                                .toPlainString());
            } catch (InvalidToolInputException e) {
                result.put("error", e.getMessage().replace("arguments.expression: ", ""));
                failed++;
            }
            results.add(result);
        }
        Map<String, Object> output = new LinkedHashMap<>();
        output.put("results", results);
        output.put("succeeded", results.size() - failed);
        output.put("failed", failed);
        return output;
    }
}
