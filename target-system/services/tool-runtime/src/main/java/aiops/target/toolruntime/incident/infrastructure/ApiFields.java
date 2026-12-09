package aiops.target.toolruntime.incident.infrastructure;

import java.util.List;
import java.util.Map;

/** 파싱된 JSON 맵에서 타입이 맞는 값만 꺼낸다. 없거나 타입이 다르면 기본값. */
final class ApiFields {

    private ApiFields() {}

    static String text(Map<?, ?> source, String key) {
        Object value = source.get(key);
        return value == null ? null : String.valueOf(value);
    }

    static long number(Map<?, ?> source, String key) {
        return source.get(key) instanceof Number number ? number.longValue() : 0L;
    }

    static Map<?, ?> map(Map<?, ?> source, String key) {
        return source.get(key) instanceof Map<?, ?> value ? value : Map.of();
    }

    static List<?> list(Map<?, ?> source, String key) {
        return source.get(key) instanceof List<?> value ? value : List.of();
    }
}
