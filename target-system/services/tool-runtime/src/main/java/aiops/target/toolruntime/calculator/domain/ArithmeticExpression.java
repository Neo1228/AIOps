package aiops.target.toolruntime.calculator.domain;

import aiops.target.toolruntime.tool.domain.InvalidToolInputException;
import java.math.BigDecimal;
import java.math.MathContext;
import java.util.function.Supplier;

/**
 * 산술식 재귀 하강 구문 분석과 계산. 스크립트 엔진·eval 미사용.
 *
 * <p>문법:
 *
 * <pre>
 * sum     := product (('+' | '-') product)*
 * product := unary (('*' | '/' | '%') unary)*
 * unary   := ('+' | '-') unary | primary
 * primary := number | '(' sum ')'
 * number  := digit+ ('.' digit+)?
 * </pre>
 *
 * <p>정밀도: 모든 연산 {@link MathContext#DECIMAL128}(유효 숫자 34자리, HALF_EVEN). {@code %}는
 * {@link BigDecimal#remainder}(부호는 피제수 기준, Java {@code %}와 동일). 길이 {@value #MAX_LENGTH}자, 괄호·단항 부호 중첩
 * {@value #MAX_DEPTH}단계 초과 입력 거부.
 */
public final class ArithmeticExpression {

    /** 식 최대 길이 (문자 수). */
    public static final int MAX_LENGTH = 256;

    /** 괄호·단항 부호 최대 중첩 단계. */
    public static final int MAX_DEPTH = 32;

    private static final MathContext MATH = MathContext.DECIMAL128;

    private final String text;
    private int position;
    private int depth;

    private ArithmeticExpression(String text) {
        this.text = text;
    }

    /** 식 계산. 구문 오류·0으로 나누기·표현 불가 결과는 {@link InvalidToolInputException}. */
    public static BigDecimal evaluate(String expression) {
        if (expression == null || expression.isBlank()) {
            throw invalid("is empty");
        }
        if (expression.length() > MAX_LENGTH) {
            throw invalid("is longer than " + MAX_LENGTH + " characters");
        }
        ArithmeticExpression parser = new ArithmeticExpression(expression);
        try {
            BigDecimal value = parser.parseSum();
            parser.skipWhitespace();
            if (parser.position < expression.length()) {
                throw parser.unexpected();
            }
            return value;
        } catch (ArithmeticException e) {
            throw invalid("result is not representable");
        }
    }

    private BigDecimal parseSum() {
        BigDecimal value = parseProduct();
        while (true) {
            skipWhitespace();
            if (consume('+')) {
                value = value.add(parseProduct(), MATH);
            } else if (consume('-')) {
                value = value.subtract(parseProduct(), MATH);
            } else {
                return value;
            }
        }
    }

    private BigDecimal parseProduct() {
        BigDecimal value = parseUnary();
        while (true) {
            skipWhitespace();
            if (consume('*')) {
                value = value.multiply(parseUnary(), MATH);
            } else if (consume('/')) {
                value = value.divide(nonZero(parseUnary()), MATH);
            } else if (consume('%')) {
                value = value.remainder(nonZero(parseUnary()), MATH);
            } else {
                return value;
            }
        }
    }

    private BigDecimal parseUnary() {
        skipWhitespace();
        if (consume('-')) {
            return nested(this::parseUnary).negate(MATH);
        }
        if (consume('+')) {
            return nested(this::parseUnary).plus(MATH);
        }
        return parsePrimary();
    }

    private BigDecimal parsePrimary() {
        skipWhitespace();
        if (consume('(')) {
            BigDecimal value = nested(this::parseSum);
            skipWhitespace();
            if (!consume(')')) {
                throw position < text.length() ? unexpected() : invalid("is missing a closing parenthesis");
            }
            return value;
        }
        if (position < text.length() && isDigit(text.charAt(position))) {
            return parseNumber();
        }
        throw position < text.length() ? unexpected() : invalid("ends unexpectedly");
    }

    private BigDecimal parseNumber() {
        int start = position;
        skipDigits();
        if (position < text.length() && text.charAt(position) == '.') {
            position++;
            if (position >= text.length() || !isDigit(text.charAt(position))) {
                throw invalid("has a malformed number at position " + (start + 1));
            }
            skipDigits();
        }
        return new BigDecimal(text.substring(start, position), MATH);
    }

    private BigDecimal nested(Supplier<BigDecimal> parse) {
        if (++depth > MAX_DEPTH) {
            throw invalid("nests deeper than " + MAX_DEPTH + " levels");
        }
        BigDecimal value = parse.get();
        depth--;
        return value;
    }

    private static BigDecimal nonZero(BigDecimal divisor) {
        if (divisor.signum() == 0) {
            throw invalid("divides by zero");
        }
        return divisor;
    }

    private boolean consume(char expected) {
        if (position < text.length() && text.charAt(position) == expected) {
            position++;
            return true;
        }
        return false;
    }

    private void skipWhitespace() {
        while (position < text.length() && Character.isWhitespace(text.charAt(position))) {
            position++;
        }
    }

    private void skipDigits() {
        while (position < text.length() && isDigit(text.charAt(position))) {
            position++;
        }
    }

    private static boolean isDigit(char c) {
        return c >= '0' && c <= '9';
    }

    private InvalidToolInputException unexpected() {
        return invalid("has an unexpected character '" + text.charAt(position) + "' at position " + (position + 1));
    }

    private static InvalidToolInputException invalid(String symptom) {
        return new InvalidToolInputException("arguments.expression: " + symptom);
    }
}
