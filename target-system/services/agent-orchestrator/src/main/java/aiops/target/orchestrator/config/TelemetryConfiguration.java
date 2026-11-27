package aiops.target.orchestrator.config;

import io.opentelemetry.api.GlobalOpenTelemetry;
import io.opentelemetry.api.trace.Tracer;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;

/**
 * 수동 span용 {@link Tracer}. 구현: OpenTelemetry Java agent가 등록한 전역 인스턴스 (ADR-0011). 에이전트 부재 시 no-op (span 미기록, 업무
 * 동작 동일).
 */
@Configuration(proxyBeanMethods = false)
public class TelemetryConfiguration {

    /** 계측 범위 이름 (instrumentation scope). */
    static final String INSTRUMENTATION_SCOPE = "aiops.target.agent-orchestrator";

    @Bean
    Tracer tracer() {
        return GlobalOpenTelemetry.getTracer(INSTRUMENTATION_SCOPE);
    }
}
