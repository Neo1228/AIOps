package aiops.target.toolruntime.calculator.domain;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import aiops.target.toolruntime.tool.domain.InvalidToolInputException;
import java.math.BigDecimal;
import java.util.Collections;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.CsvSource;

class ArithmeticExpressionTests {

    @ParameterizedTest(name = "{0} = {1}")
    @CsvSource(
            delimiter = '|',
            value = {
                "1 + 2 * 3              | 7",
                "(1 + 2) * 3            | 9",
                "10 - 4 - 3             | 3",
                "100 / 10 / 5           | 2",
                "2 * 3 % 4              | 2",
                "-3 + 5                 | 2",
                "-(2 + 3) * 2           | -10",
                "--3                    | 3",
                "+4 - -4                | 8",
                "0.1 + 0.2              | 0.3",
                "10 / 4                 | 2.5",
                "7 % 3                  | 1",
                "-7 % 3                 | -1",
                "5.5 % 2                | 1.5",
                "1.50 * 2               | 3",
                "2 - 2                  | 0",
                "'  ( ( 42 ) ) '        | 42",
                "1/3                    | 0.3333333333333333333333333333333333",
                "2/3                    | 0.6666666666666666666666666666666667",
                "123456789 * 987654321  | 121932631112635269",
            })
    void evaluatesExpression(String expression, String expected) {
        assertThat(ArithmeticExpression.evaluate(expression)
                        .stripTrailingZeros()
                        .toPlainString())
                .isEqualTo(expected);
    }

    @Test
    void returnsExactDecimalWithoutBinaryFloatingPointError() {
        assertThat(ArithmeticExpression.evaluate("0.1 * 3")).isEqualByComparingTo(new BigDecimal("0.3"));
    }

    @ParameterizedTest(name = "[{0}] -> {1}")
    @CsvSource(
            delimiter = '|',
            value = {
                "1 / 0                  | arguments.expression: divides by zero",
                "1 % (2 - 2)            | arguments.expression: divides by zero",
                "''                     | arguments.expression: is empty",
                "'   '                  | arguments.expression: is empty",
                "2 +                    | arguments.expression: ends unexpectedly",
                "(1 + 2                 | arguments.expression: is missing a closing parenthesis",
                "1 + 2)                 | arguments.expression: has an unexpected character ')' at position 6",
                "2 ^ 3                  | arguments.expression: has an unexpected character '^' at position 3",
                "abs(1)                 | arguments.expression: has an unexpected character 'a' at position 1",
                "1..2                   | arguments.expression: has a malformed number at position 1",
                "3.                     | arguments.expression: has a malformed number at position 1",
                ".5                     | arguments.expression: has an unexpected character '.' at position 1",
                "1 2                    | arguments.expression: has an unexpected character '2' at position 3",
                "2 ** 3                 | arguments.expression: has an unexpected character '*' at position 4",
                "1e3                    | arguments.expression: has an unexpected character 'e' at position 2",
                "99999999999999999999999999999999999999 % 7 | arguments.expression: result is not representable",
            })
    void rejectsInvalidExpression(String expression, String message) {
        assertThatThrownBy(() -> ArithmeticExpression.evaluate(expression))
                .isInstanceOf(InvalidToolInputException.class)
                .hasMessage(message);
    }

    @Test
    void rejectsOverlyLongExpression() {
        String longest = "1+".repeat(127) + "1";
        assertThat(longest).hasSize(ArithmeticExpression.MAX_LENGTH - 1);
        assertThat(ArithmeticExpression.evaluate(longest)).isEqualByComparingTo("128");

        assertThatThrownBy(() -> ArithmeticExpression.evaluate("1+".repeat(128) + "1"))
                .isInstanceOf(InvalidToolInputException.class)
                .hasMessage("arguments.expression: is longer than 256 characters");
    }

    @Test
    void rejectsNestingDeeperThanLimit() {
        int depth = ArithmeticExpression.MAX_DEPTH;
        assertThat(ArithmeticExpression.evaluate("(".repeat(depth) + "1" + ")".repeat(depth)))
                .isEqualByComparingTo("1");
        assertThat(ArithmeticExpression.evaluate("-".repeat(depth) + "1")).isEqualByComparingTo("1");

        assertThatThrownBy(() -> ArithmeticExpression.evaluate("(".repeat(depth + 1) + "1" + ")".repeat(depth + 1)))
                .hasMessage("arguments.expression: nests deeper than 32 levels");
        assertThatThrownBy(() -> ArithmeticExpression.evaluate("-".repeat(depth + 1) + "1"))
                .hasMessage("arguments.expression: nests deeper than 32 levels");
    }

    @Test
    void roundsLargeResultsToThirtyFourSignificantDigits() {
        String factors = String.join("*", Collections.nCopies(20, "99999999999"));

        BigDecimal result = ArithmeticExpression.evaluate(factors);

        assertThat(result.precision()).isLessThanOrEqualTo(34);
        assertThat(result.toPlainString()).hasSizeGreaterThan(200);
    }
}
