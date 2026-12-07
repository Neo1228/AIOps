package aiops.target.llmgateway.config;

import aiops.target.llmgateway.invocation.application.IdempotencyStore;
import aiops.target.llmgateway.invocation.application.InMemoryIdempotencyStore;
import aiops.target.llmgateway.invocation.application.ModelInvocationService;
import aiops.target.llmgateway.invocation.infrastructure.HttpModelProvider;
import aiops.target.llmgateway.invocation.infrastructure.SqsModelUsageEventPublisher;
import aiops.target.llmgateway.observation.ResponseModelRecordingProvider;
import aiops.target.llmgateway.observation.TracedModelUsageEventPublisher;
import aiops.target.shared.ssm.SsmClients;
import io.micrometer.core.instrument.MeterRegistry;
import io.opentelemetry.api.trace.Tracer;
import java.net.URI;
import java.time.Clock;
import java.time.Duration;
import java.util.Optional;
import org.springframework.boot.context.properties.EnableConfigurationProperties;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.scheduling.annotation.EnableScheduling;
import software.amazon.awssdk.http.apache5.Apache5HttpClient;
import software.amazon.awssdk.regions.Region;
import software.amazon.awssdk.services.sqs.SqsClient;
import software.amazon.awssdk.services.sqs.SqsClientBuilder;
import software.amazon.awssdk.services.ssm.SsmClient;

/**
 * 유스케이스 조립: 제공자 HTTP 클라이언트, SQS·SSM 클라이언트(하위 대상별 커넥션 풀 분리), 멱등 기록, 시계.
 *
 * <p>제공자 read timeout: 시작 시 SSM {@value #READ_TIMEOUT_PARAMETER} 조회 후 5초 주기 갱신, 실패·부재·해석 불가 시
 * 마지막 값(시작 시 {@code aiops.target.downstream.llm-provider.read-timeout} 대체값) 유지 (ADR-0020).
 */
@Configuration(proxyBeanMethods = false)
@EnableScheduling
@EnableConfigurationProperties(LlmGatewayProperties.class)
public class LlmGatewayConfiguration {

    /** 제공자 read timeout SSM 파라미터 이름. */
    public static final String READ_TIMEOUT_PARAMETER = "/aiops/target/llm-gateway/llm-provider-read-timeout";

    @Bean
    Clock clock() {
        return Clock.systemUTC();
    }

    @Bean
    SsmClient ssmClient(LlmGatewayProperties properties) {
        LlmGatewayProperties.Aws aws = properties.aws();
        return SsmClients.create(
                aws.region(),
                aws.endpointUrl(),
                aws.connectTimeout(),
                properties.parameterStore().callTimeout());
    }

    @Bean
    SqsClient sqsClient(LlmGatewayProperties properties) {
        LlmGatewayProperties.Aws aws = properties.aws();
        Duration sendTimeout = properties.usageEvents().sendTimeout();
        SqsClientBuilder builder = SqsClient.builder()
                .region(Region.of(aws.region()))
                .httpClientBuilder(Apache5HttpClient.builder()
                        .connectionTimeout(aws.connectTimeout())
                        .socketTimeout(sendTimeout))
                .overrideConfiguration(c -> c.apiCallTimeout(sendTimeout));
        endpoint(aws).ifPresent(builder::endpointOverride);
        return builder.build();
    }

    @Bean
    HttpModelProvider modelProvider(LlmGatewayProperties properties, ProviderReadTimeoutSettings readTimeoutSettings) {
        LlmGatewayProperties.LlmProvider provider = properties.downstream().llmProvider();
        return new HttpModelProvider(provider.baseUrl(), provider.connectTimeout(), readTimeoutSettings::current);
    }

    @Bean
    SqsModelUsageEventPublisher modelUsageEventPublisher(
            SqsClient sqsClient, LlmGatewayProperties properties, MeterRegistry meterRegistry) {
        SqsModelUsageEventPublisher publisher = new SqsModelUsageEventPublisher(
                sqsClient, properties.usageEvents().queueName(), meterRegistry);
        publisher.resolveQueueUrl();
        return publisher;
    }

    @Bean
    IdempotencyStore idempotencyStore(Clock clock, LlmGatewayProperties properties) {
        return new InMemoryIdempotencyStore(clock, properties.idempotency().retention());
    }

    @Bean
    ModelInvocationService modelInvocationService(
            HttpModelProvider modelProvider,
            SqsModelUsageEventPublisher publisher,
            IdempotencyStore idempotencyStore,
            Clock clock,
            LlmGatewayProperties properties,
            Tracer tracer) {
        // 응답 모델 속성·SQS 발행 span: 장식(decorator)으로 부착, 호출·발행 동작 동일 (ADR-0011)
        return new ModelInvocationService(
                new ResponseModelRecordingProvider(modelProvider),
                new TracedModelUsageEventPublisher(
                        publisher, properties.usageEvents().queueName(), tracer),
                idempotencyStore,
                clock);
    }

    private static Optional<URI> endpoint(LlmGatewayProperties.Aws aws) {
        return aws.endpointUrl() == null || aws.endpointUrl().isBlank()
                ? Optional.empty()
                : Optional.of(URI.create(aws.endpointUrl()));
    }
}
