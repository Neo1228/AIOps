package aiops.target.llmgateway.config;

import aiops.target.llmgateway.invocation.application.InMemoryIdempotencyStore;
import aiops.target.llmgateway.invocation.application.ModelInvocationService;
import aiops.target.llmgateway.invocation.infrastructure.FixedModelProvider;
import aiops.target.llmgateway.invocation.infrastructure.RecordingModelUsageEventPublisher;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.time.ZoneOffset;
import org.springframework.boot.test.context.TestConfiguration;
import org.springframework.context.annotation.Bean;

/** API slice 테스트용 유스케이스 조립: 정해진 응답 제공자, 발행 기록, 고정 시계. */
@TestConfiguration(proxyBeanMethods = false)
public class FixedProviderApplicationConfiguration {

    public static final Instant NOW = Instant.parse("2026-11-27T10:00:00Z");

    @Bean
    FixedModelProvider fixedModelProvider() {
        return new FixedModelProvider();
    }

    @Bean
    RecordingModelUsageEventPublisher recordingModelUsageEventPublisher() {
        return new RecordingModelUsageEventPublisher();
    }

    @Bean
    ModelInvocationService modelInvocationService(
            FixedModelProvider provider, RecordingModelUsageEventPublisher publisher) {
        Clock clock = Clock.fixed(NOW, ZoneOffset.UTC);
        return new ModelInvocationService(
                provider, publisher, new InMemoryIdempotencyStore(clock, Duration.ofMinutes(10)), clock);
    }
}
