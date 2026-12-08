package aiops.target.toolruntime.tool.domain;

import java.math.BigDecimal;
import java.math.BigInteger;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;

/**
 * 툴 입력 스키마: JSON 객체 하나, 정의된 속성만 허용({@code additionalProperties: false}).
 *
 * <p>검증 범위: 현재 툴이 쓰는 JSON Schema 부분 집합(type, required, minLength·maxLength, minimum·maximum,
 * additionalProperties)만. 타입은 string, integer, number, boolean. 범용 JSON Schema 검증기 대신 이 부분 집합의 직접 구현
 * (ADR-0007).
 */
public record InputSchema(List<InputProperty> properties) {

    public InputSchema {
        properties = List.copyOf(properties);
        Set<String> names = new HashSet<>();
        for (InputProperty property : properties) {
            if (!names.add(property.name())) {
                throw new IllegalArgumentException("duplicate input property: " + property.name());
            }
        }
    }

    public static InputSchema of(InputProperty... properties) {
        return new InputSchema(List.of(properties));
    }

    /** 계약 {@code ToolDefinition.input_schema}로 노출하는 JSON Schema 객체 (키 순서 고정). */
    public Map<String, Object> toJsonSchema() {
        Map<String, Object> props = new LinkedHashMap<>();
        List<String> required = new ArrayList<>();
        for (InputProperty property : properties) {
            props.put(property.name(), propertySchema(property));
            if (property.required()) {
                required.add(property.name());
            }
        }
        Map<String, Object> schema = new LinkedHashMap<>();
        schema.put("type", "object");
        schema.put("properties", props);
        schema.put("required", required);
        schema.put("additionalProperties", false);
        return schema;
    }

    /**
     * 입력 검증 후 기본값 적용 결과 반환. 첫 위반 항목을 {@link InvalidToolInputException}으로 보고.
     *
     * @param arguments JSON 객체의 Java 표현 (값: String, Number, Boolean, List, Map, null)
     */
    public ToolArguments validate(Map<String, ?> arguments) {
        if (arguments == null) {
            throw new InvalidToolInputException("arguments: must be an object");
        }
        for (String name : arguments.keySet()) {
            if (properties.stream().noneMatch(p -> p.name().equals(name))) {
                throw new InvalidToolInputException("arguments." + name + ": is not allowed");
            }
        }
        Map<String, Object> values = new LinkedHashMap<>();
        for (InputProperty property : properties) {
            String path = "arguments." + property.name();
            if (!arguments.containsKey(property.name())) {
                if (property.required()) {
                    throw new InvalidToolInputException(path + ": is required");
                }
                if (property.defaultValue() != null) {
                    values.put(property.name(), property.defaultValue());
                }
                continue;
            }
            Object value = arguments.get(property.name());
            values.put(
                    property.name(),
                    switch (property.type()) {
                        case STRING -> checkString(path, property, value);
                        case INTEGER -> checkInteger(path, property, value);
                        case NUMBER -> checkNumber(path, property, value);
                        case BOOLEAN -> checkBoolean(path, value);
                    });
        }
        return new ToolArguments(values);
    }

    private static Map<String, Object> propertySchema(InputProperty property) {
        Map<String, Object> schema = new LinkedHashMap<>();
        schema.put("type", property.type().jsonSchemaType());
        schema.put("description", property.description());
        switch (property.type()) {
            case STRING -> {
                schema.put("minLength", property.lowerBound());
                schema.put("maxLength", property.upperBound());
            }
            case INTEGER -> {
                schema.put("minimum", property.lowerBound());
                schema.put("maximum", property.upperBound());
            }
            case NUMBER -> {
                if (property.numericMinimum() != null) {
                    schema.put("minimum", property.numericMinimum());
                }
                if (property.numericMaximum() != null) {
                    schema.put("maximum", property.numericMaximum());
                }
            }
            case BOOLEAN -> {
                // 범위 없음
            }
        }
        if (property.defaultValue() != null) {
            schema.put("default", property.defaultValue());
        }
        return schema;
    }

    private static String checkString(String path, InputProperty property, Object value) {
        if (!(value instanceof String text)) {
            throw new InvalidToolInputException(path + ": must be a string");
        }
        long length = text.codePointCount(0, text.length());
        if (length < property.lowerBound() || length > property.upperBound()) {
            throw new InvalidToolInputException(path + ": length must be between " + property.lowerBound() + " and "
                    + property.upperBound() + " characters");
        }
        return text;
    }

    private static Long checkInteger(String path, InputProperty property, Object value) {
        BigInteger integer = integerValue(value);
        if (integer == null) {
            throw new InvalidToolInputException(path + ": must be an integer");
        }
        if (integer.compareTo(BigInteger.valueOf(property.lowerBound())) < 0
                || integer.compareTo(BigInteger.valueOf(property.upperBound())) > 0) {
            throw new InvalidToolInputException(
                    path + ": must be between " + property.lowerBound() + " and " + property.upperBound());
        }
        return integer.longValueExact();
    }

    private static Double checkNumber(String path, InputProperty property, Object value) {
        if (!(value instanceof Number number)) {
            throw new InvalidToolInputException(path + ": must be a number");
        }
        double decimal = number.doubleValue();
        if (!Double.isFinite(decimal)) {
            throw new InvalidToolInputException(path + ": must be a finite number");
        }
        if ((property.numericMinimum() != null && decimal < property.numericMinimum())
                || (property.numericMaximum() != null && decimal > property.numericMaximum())) {
            throw new InvalidToolInputException(
                    path + ": must be between " + property.numericMinimum() + " and " + property.numericMaximum());
        }
        return decimal;
    }

    private static Boolean checkBoolean(String path, Object value) {
        if (!(value instanceof Boolean bool)) {
            throw new InvalidToolInputException(path + ": must be a boolean");
        }
        return bool;
    }

    /** JSON Schema integer 판정: 소수부 0인 수 포함 (예: 3.0). 정수가 아니면 null. */
    private static BigInteger integerValue(Object value) {
        if (value instanceof Integer || value instanceof Long || value instanceof Short || value instanceof Byte) {
            return BigInteger.valueOf(((Number) value).longValue());
        }
        if (value instanceof BigInteger big) {
            return big;
        }
        BigDecimal decimal;
        if (value instanceof BigDecimal d) {
            decimal = d;
        } else if (value instanceof Double || value instanceof Float) {
            double d = ((Number) value).doubleValue();
            if (Double.isNaN(d) || Double.isInfinite(d)) {
                return null;
            }
            decimal = BigDecimal.valueOf(d);
        } else {
            return null;
        }
        try {
            return decimal.toBigIntegerExact();
        } catch (ArithmeticException e) {
            return null;
        }
    }
}
