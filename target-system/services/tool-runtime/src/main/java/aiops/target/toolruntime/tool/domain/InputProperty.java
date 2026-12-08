package aiops.target.toolruntime.tool.domain;

import java.util.List;
import java.util.Objects;

/**
 * 툴 입력 속성 하나의 스키마.
 *
 * <p>범위의 의미: {@link InputType#STRING}은 문자 수(code point) {@code minLength}~{@code maxLength},
 * {@link InputType#INTEGER}는 값 {@code minimum}~{@code maximum}. 둘 다 양 끝 포함.
 *
 * @param defaultValue 생략 시 적용 값. 필수 속성이면 null
 */
public record InputProperty(
        String name,
        InputType type,
        String description,
        boolean required,
        long lowerBound,
        long upperBound,
        Object defaultValue,
        Double numericMinimum,
        Double numericMaximum,
        InputType itemType,
        List<InputProperty> nestedProperties,
        List<InputProperty> itemProperties) {

    public InputProperty {
        Objects.requireNonNull(name, "name must not be null");
        Objects.requireNonNull(type, "type must not be null");
        Objects.requireNonNull(description, "description must not be null");
        if (lowerBound > upperBound) {
            throw new IllegalArgumentException("lowerBound must not exceed upperBound");
        }
        if (required && defaultValue != null) {
            throw new IllegalArgumentException("required property must not have a default value");
        }
        if (numericMinimum != null && numericMaximum != null && numericMinimum > numericMaximum) {
            throw new IllegalArgumentException("numericMinimum must not exceed numericMaximum");
        }
        nestedProperties = nestedProperties == null ? List.of() : List.copyOf(nestedProperties);
        itemProperties = itemProperties == null ? List.of() : List.copyOf(itemProperties);
        if (type == InputType.ARRAY) {
            boolean primitiveItems = itemType != null;
            boolean objectItems = !itemProperties.isEmpty();
            if (primitiveItems == objectItems) {
                throw new IllegalArgumentException("array property requires exactly one of itemType or itemProperties");
            }
        } else if (itemType != null || !itemProperties.isEmpty()) {
            throw new IllegalArgumentException("itemType and itemProperties are only allowed for array properties");
        }
    }

    /** 기존 11개 인자 생성 경로. 객체 배열이 아닌 속성. */
    public InputProperty(
            String name,
            InputType type,
            String description,
            boolean required,
            long lowerBound,
            long upperBound,
            Object defaultValue,
            Double numericMinimum,
            Double numericMaximum,
            InputType itemType,
            List<InputProperty> nestedProperties) {
        this(
                name,
                type,
                description,
                required,
                lowerBound,
                upperBound,
                defaultValue,
                numericMinimum,
                numericMaximum,
                itemType,
                nestedProperties,
                List.of());
    }

    /** 기존 문자열·정수 속성 생성 경로. 소수·불리언 범위는 미설정. */
    public InputProperty(
            String name,
            InputType type,
            String description,
            boolean required,
            long lowerBound,
            long upperBound,
            Object defaultValue) {
        this(name, type, description, required, lowerBound, upperBound, defaultValue, null, null, null, null);
    }

    /** 필수 문자열 속성. */
    public static InputProperty requiredString(String name, String description, int minLength, int maxLength) {
        return new InputProperty(name, InputType.STRING, description, true, minLength, maxLength, null);
    }

    /** 선택 문자열 속성. 생략 시 defaultValue. */
    public static InputProperty optionalString(
            String name, String description, int minLength, int maxLength, String defaultValue) {
        return new InputProperty(name, InputType.STRING, description, false, minLength, maxLength, defaultValue);
    }

    /** 선택 정수 속성. 생략 시 defaultValue. */
    public static InputProperty optionalInteger(
            String name, String description, long minimum, long maximum, long defaultValue) {
        return new InputProperty(name, InputType.INTEGER, description, false, minimum, maximum, defaultValue);
    }

    /** 필수 소수 속성. */
    public static InputProperty requiredNumber(String name, String description, Double minimum, Double maximum) {
        return new InputProperty(name, InputType.NUMBER, description, true, 0, 0, null, minimum, maximum, null, null);
    }

    /** 선택 소수 속성. 생략 시 defaultValue. */
    public static InputProperty optionalNumber(
            String name, String description, Double minimum, Double maximum, Double defaultValue) {
        return new InputProperty(
                name, InputType.NUMBER, description, false, 0, 0, defaultValue, minimum, maximum, null, null);
    }

    /** 필수 불리언 속성. */
    public static InputProperty requiredBoolean(String name, String description) {
        return new InputProperty(name, InputType.BOOLEAN, description, true, 0, 0, null, null, null, null, null);
    }

    /** 선택 불리언 속성. 생략 시 defaultValue. */
    public static InputProperty optionalBoolean(String name, String description, boolean defaultValue) {
        return new InputProperty(
                name, InputType.BOOLEAN, description, false, 0, 0, defaultValue, null, null, null, null);
    }

    /** 필수 원시 타입 배열 속성. minItems·maxItems는 양 끝 포함. */
    public static InputProperty requiredArray(
            String name, String description, InputType itemType, int minItems, int maxItems) {
        return new InputProperty(
                name, InputType.ARRAY, description, true, minItems, maxItems, null, null, null, itemType, null);
    }

    /** 선택 원시 타입 배열 속성. 생략 시 defaultValue. */
    public static InputProperty optionalArray(
            String name, String description, InputType itemType, int minItems, int maxItems, List<?> defaultValue) {
        return new InputProperty(
                name,
                InputType.ARRAY,
                description,
                false,
                minItems,
                maxItems,
                defaultValue,
                null,
                null,
                itemType,
                null);
    }

    /** 필수 객체 속성. */
    public static InputProperty requiredObject(String name, String description, List<InputProperty> properties) {
        return new InputProperty(name, InputType.OBJECT, description, true, 0, 0, null, null, null, null, properties);
    }

    /** 선택 객체 속성. 생략 시 defaultValue. */
    public static InputProperty optionalObject(
            String name, String description, List<InputProperty> properties, Object defaultValue) {
        return new InputProperty(
                name, InputType.OBJECT, description, false, 0, 0, defaultValue, null, null, null, properties);
    }

    /** 필수 객체 배열 속성. 각 항목은 properties 스키마의 객체. */
    public static InputProperty requiredObjectArray(
            String name, String description, List<InputProperty> properties, int minItems, int maxItems) {
        return new InputProperty(
                name, InputType.ARRAY, description, true, minItems, maxItems, null, null, null, null, null, properties);
    }

    /** 선택 객체 배열 속성. 생략 시 defaultValue. */
    public static InputProperty optionalObjectArray(
            String name,
            String description,
            List<InputProperty> properties,
            int minItems,
            int maxItems,
            List<?> defaultValue) {
        return new InputProperty(
                name,
                InputType.ARRAY,
                description,
                false,
                minItems,
                maxItems,
                defaultValue,
                null,
                null,
                null,
                null,
                properties);
    }
}
