package aiops.target.toolruntime.tool.domain;

import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.Map;

/** 스키마 검증과 기본값 적용을 마친 툴 입력. 생성은 {@link InputSchema#validate} 전용. */
public final class ToolArguments {

    private final Map<String, Object> values;

    ToolArguments(Map<String, Object> values) {
        this.values = Collections.unmodifiableMap(new LinkedHashMap<>(values));
    }

    /** 문자열 속성 값. 생략·기본값 부재 시 null. */
    public String string(String name) {
        return (String) values.get(name);
    }

    /** 정수 속성 값. 생략·기본값 부재 시 null. */
    public Long integer(String name) {
        return (Long) values.get(name);
    }

    /** 소수 속성 값. 생략·기본값 부재 시 null. */
    public Double number(String name) {
        return (Double) values.get(name);
    }

    /** 불리언 속성 값. 생략·기본값 부재 시 null. */
    public Boolean booleanValue(String name) {
        return (Boolean) values.get(name);
    }

    public Map<String, Object> asMap() {
        return values;
    }

    @Override
    public boolean equals(Object other) {
        return other instanceof ToolArguments that && values.equals(that.values);
    }

    @Override
    public int hashCode() {
        return values.hashCode();
    }

    @Override
    public String toString() {
        return "ToolArguments" + values.keySet();
    }
}
