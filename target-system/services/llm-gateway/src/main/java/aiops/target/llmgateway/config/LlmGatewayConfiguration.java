package aiops.target.llmgateway.config;

import aiops.target.llmgateway.invocation.application.IdempotencyStore;
import aiops.target.llmgateway.invocation.application.InMemoryIdempotencyStore;
import aiops.target.llmgateway.invocation.application.ModelInvocationService;
import aiops.target.llmgateway.invocation.infrastructure.HttpModelProvider;
import aiops.target.llmgateway.invocation.infrastructure.SqsModelUsageEventPublisher;
import aiops.target.llmgateway.invocation.infrastructure.SsmParameterStore;
import io.micrometer.core.instrument.MeterRegistry;
import java.net.URI;
import java.time.Clock;
import java.time.Duration;
import java.util.Optional;
import java.util.regex.Pattern;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.context.properties.EnableConfigurationProperties;
import org.springframework.boot.convert.DurationStyle;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import software.amazon.awssdk.http.apache5.Apache5HttpClient;
import software.amazon.awssdk.regions.Region;
import software.amazon.awssdk.services.sqs.SqsClient;
import software.amazon.awssdk.services.sqs.SqsClientBuilder;
import software.amazon.awssdk.services.ssm.SsmClient;
import software.amazon.awssdk.services.ssm.SsmClientBuilder;

/**
 * 유스케이스 조립: 제공자 HTTP 클라이언트, SQS·SSM 클라이언트(하위 대상별 커넥션 풀 분리), 멱등 기록, 시계.
 *
 * <p>제공자 read timeout: 시작 시 SSM {@value #READ_TIMEOUT_PARAMETER} 1회 조회, 실패·부재·해석 불가 시
 * {@code aiops.target.downstream.llm-provider.read-timeout} 대체값. 값 변경 반영은 재시작 필요 (ADR-0006).
 */
@Configuration(proxyBeanMethods = false)
@EnableConfigurationProperties(LlmGatewayProperties.class)
public class LlmGatewayConfiguration {

    /** 제공자 read timeout SSM 파라미터 이름. */
    public static final String READ_TIMEOUT_PARAMETER = "/aiops/target/llm-gateway/llm-provider-read-timeout";

    private static final Logger log = LoggerFactory.getLogger(LlmGatewayConfiguration.class);
    private static final Pattern UNITLESS_NUMBER = Pattern.compile("[-+]?\\d+");

    @Bean
    Clock clock() {
        return Clock.systemUTC();
    }

    @Bean
    SsmClient ssmClient(LlmGatewayProperties properties) {
        LlmGatewayProperties.Aws aws = properties.aws();
        SsmClientBuilder builder = SsmClient.builder()
                .region(Region.of(aws.region()))
                .httpClientBuilder(Apache5HttpClient.builder()
                        .maxConnections(2)
                        .connectionTimeout(aws.connectTimeout())
                        .socketTimeout(properties.parameterStore().callTimeout()))
                .overrideConfiguration(
                        c -> c.apiCallTimeout(properties.parameterStore().callTimeout()));
        endpoint(aws).ifPresent(builder::endpointOverride);
        return builder.build();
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
    HttpModelProvider modelProvider(LlmGatewayProperties properties, SsmClient ssmClient) {
        LlmGatewayProperties.LlmProvider provider = properties.downstream().llmProvider();
        Optional<String> parameter = properties.parameterStore().enabled()
                ? new SsmParameterStore(ssmClient).findValue(READ_TIMEOUT_PARAMETER)
                : Optional.empty();
        Optional<Duration> fromParameterStore = parameter.flatMap(LlmGatewayConfiguration::parseTimeout);
        Duration readTimeout = fromParameterStore.orElse(provider.readTimeout());
        String source = fromParameterStore.isPresent() ? "ssm" : "application-property";
        log.atInfo()
                .setMessage("llm-provider read timeout applied: {} (source: {})")
                .addArgument(readTimeout)
                .addArgument(source)
                .addKeyValue("event", "downstream_timeout_applied")
                .addKeyValue("server.service.name", "llm-provider")
                .addKeyValue("read_timeout_ms", readTimeout.toMillis())
                .addKeyValue("source", source)
                .log();
        return new HttpModelProvider(provider.baseUrl(), provider.connectTimeout(), readTimeout);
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
            Clock clock) {
        return new ModelInvocationService(modelProvider, publisher, idempotencyStore, clock);
    }

    /**
     * SSM 값 해석: 단위 있는 값({@code 10s}, {@code 50ms}), ISO-8601({@code PT10S}). 단위 없는 숫자(ms 해석 위험)·0 이하·해석 불가
     * 값은 빈 값.
     */
    static Optional<Duration> parseTimeout(String value) {
        try {
            String trimmed = value.trim();
            if (UNITLESS_NUMBER.matcher(trimmed).matches()) {
                throw new IllegalArgumentException("timeout must have a unit");
            }
            Duration parsed = DurationStyle.detectAndParse(trimmed);
            if (parsed.isNegative() || parsed.isZero()) {
                throw new IllegalArgumentException("timeout must be positive");
            }
            return Optional.of(parsed);
        } catch (IllegalArgumentException e) {
            log.atWarn()
                    .setMessage("ssm parameter value ignored: {}={}")
                    .addArgument(READ_TIMEOUT_PARAMETER)
                    .addArgument(value)
                    .addKeyValue("event", "ssm_parameter_value_ignored")
                    .addKeyValue("parameter", READ_TIMEOUT_PARAMETER)
                    .addKeyValue("value", value)
                    .log();
            return Optional.empty();
        }
    }

    private static Optional<URI> endpoint(LlmGatewayProperties.Aws aws) {
        return aws.endpointUrl() == null || aws.endpointUrl().isBlank()
                ? Optional.empty()
                : Optional.of(URI.create(aws.endpointUrl()));
    }
}
