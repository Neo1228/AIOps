package aiops.target.orchestrator.config;

import aiops.target.shared.ssm.SsmParameterStore;
import aiops.target.shared.ssm.SsmTimeouts;
import java.time.Duration;
import java.util.Map;
import java.util.Optional;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.atomic.AtomicReference;
import java.util.function.Supplier;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.scheduling.annotation.Scheduled;

/**
 * agent-orchestrator 시간 설정의 SSM 조회 어댑터: 파라미터 경로 접두사를 붙여 공용 해석({@link SsmTimeouts})에 넘긴다.
 * 시작 시 조회 후 5초 주기로 갱신 (ADR-0020). 값 변경·조회 실패 시 마지막 적용 값 유지.
 */
final class ParameterStoreTimeouts {

    private static final Logger log = LoggerFactory.getLogger(ParameterStoreTimeouts.class);

    static final String PREFIX = "/aiops/target/agent-orchestrator/";

    private final Optional<SsmParameterStore> parameterStore;
    private final Map<String, AtomicReference<Duration>> entries = new ConcurrentHashMap<>();

    ParameterStoreTimeouts(Optional<SsmParameterStore> parameterStore) {
        this.parameterStore = parameterStore;
    }

    /**
     * @param key 파라미터 이름의 마지막 부분 (예: {@code llm-gateway-read-timeout})
     * @param fallback 설정 대체값
     */
    Duration resolve(String key, Duration fallback) {
        String name = PREFIX + key;
        return SsmTimeouts.resolve(name, fallback, parameterStore.flatMap(store -> store.findValue(name)));
    }

    /** 런타임 갱신 대상 등록. 반환 supplier는 매 호출 최신 적용 값을 읽는다. */
    Supplier<Duration> supplier(String key, Duration fallback) {
        AtomicReference<Duration> reference = new AtomicReference<>(resolve(key, fallback));
        entries.put(key, reference);
        return reference::get;
    }

    @Scheduled(fixedDelayString = "${aiops.target.agent-orchestrator.timeout-refresh-ms:5000}")
    void refresh() {
        entries.forEach((key, reference) -> {
            String name = PREFIX + key;
            try {
                Optional<String> raw = parameterStore.flatMap(store -> store.findValue(name));
                Optional<Duration> parsed = raw.flatMap(value -> SsmTimeouts.parse(name, value));
                parsed.ifPresent(next -> {
                    Duration previous = reference.getAndSet(next);
                    if (!previous.equals(next)) {
                        log.atInfo()
                                .setMessage("downstream read timeout changed: {}={} -> {}")
                                .addArgument(key)
                                .addArgument(previous)
                                .addArgument(next)
                                .addKeyValue("event", "downstream_read_timeout_changed")
                                .addKeyValue("parameter", name)
                                .addKeyValue("timeout_ms", next.toMillis())
                                .log();
                    }
                });
            } catch (RuntimeException e) {
                log.atWarn()
                        .setMessage("downstream read timeout lookup failed: {}")
                        .addArgument(e.getMessage())
                        .addKeyValue("event", "downstream_read_timeout_lookup_failed")
                        .addKeyValue("parameter", name)
                        .log();
            }
        });
    }
}
