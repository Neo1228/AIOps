package aiops.target.llmgateway.config;

import aiops.target.shared.ssm.SsmParameterStore;
import aiops.target.shared.ssm.SsmTimeouts;
import java.time.Duration;
import java.util.Optional;
import java.util.concurrent.atomic.AtomicReference;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;
import software.amazon.awssdk.services.ssm.SsmClient;

/**
 * 제공자 read timeout 런타임 갱신 (ADR-0020).
 *
 * <p>시작 시 SSM 값을 적용하고, 5초 주기로 다시 조회한다. 값 변경·조회 실패 시 마지막 적용 값을 유지한다. 조치 runbook이 SSM
 * 값을 바꾸면 재시작 없이 다음 요청부터 반영된다.
 */
@Component
public class ProviderReadTimeoutSettings {

    private static final Logger log = LoggerFactory.getLogger(ProviderReadTimeoutSettings.class);

    private final SsmParameterStore parameterStore;
    private final AtomicReference<Duration> current;

    public ProviderReadTimeoutSettings(LlmGatewayProperties properties, SsmClient ssmClient) {
        LlmGatewayProperties.LlmProvider provider = properties.downstream().llmProvider();
        this.parameterStore = properties.parameterStore().enabled() ? new SsmParameterStore(ssmClient) : null;
        this.current = new AtomicReference<>(
                SsmTimeouts.resolve(LlmGatewayConfiguration.READ_TIMEOUT_PARAMETER, provider.readTimeout(), read()));
    }

    public Duration current() {
        return current.get();
    }

    @Scheduled(fixedDelayString = "${aiops.target.llm-gateway.read-timeout-refresh-ms:5000}")
    public void refresh() {
        Optional<Duration> parsed =
                read().flatMap(raw -> SsmTimeouts.parse(LlmGatewayConfiguration.READ_TIMEOUT_PARAMETER, raw));
        parsed.ifPresent(next -> {
            Duration previous = current.getAndSet(next);
            if (!previous.equals(next)) {
                log.atInfo()
                        .setMessage("provider read timeout changed: {} -> {}")
                        .addArgument(previous)
                        .addArgument(next)
                        .addKeyValue("event", "provider_read_timeout_changed")
                        .addKeyValue("timeout_ms", next.toMillis())
                        .log();
            }
        });
    }

    private Optional<String> read() {
        if (parameterStore == null) {
            return Optional.empty();
        }
        try {
            return parameterStore.findValue(LlmGatewayConfiguration.READ_TIMEOUT_PARAMETER);
        } catch (RuntimeException e) {
            log.atWarn()
                    .setMessage("provider read timeout lookup failed: {}")
                    .addArgument(e.getMessage())
                    .addKeyValue("event", "provider_read_timeout_lookup_failed")
                    .log();
            return Optional.empty();
        }
    }
}
