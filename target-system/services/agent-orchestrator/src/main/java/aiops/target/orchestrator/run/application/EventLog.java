package aiops.target.orchestrator.run.application;

import org.slf4j.Logger;
import org.slf4j.event.Level;
import org.slf4j.spi.LoggingEventBuilder;

/**
 * 사건 로그 (design-conventions §7.4 {@code event} 키). 키-값은 SLF4J key-value와 메시지 양쪽에 기록: JSON 구조화 출력 전환(P0-11)
 * 전까지 평문 로그에서도 조회 가능. 프롬프트·응답 본문 기록 금지.
 */
final class EventLog {

    private EventLog() {}

    static void info(Logger log, String event, Object... keyValues) {
        write(log.atLevel(Level.INFO), event, keyValues);
    }

    static void warn(Logger log, String event, Object... keyValues) {
        write(log.atLevel(Level.WARN), event, keyValues);
    }

    private static void write(LoggingEventBuilder builder, String event, Object... keyValues) {
        LoggingEventBuilder current = builder.addKeyValue("event", event);
        StringBuilder message = new StringBuilder(event);
        for (int i = 0; i + 1 < keyValues.length; i += 2) {
            String key = (String) keyValues[i];
            Object value = keyValues[i + 1];
            current = current.addKeyValue(key, value);
            message.append(' ').append(key).append('=').append(value);
        }
        current.log(message.toString());
    }
}
