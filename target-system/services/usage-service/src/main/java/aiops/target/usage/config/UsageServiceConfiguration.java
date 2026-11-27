package aiops.target.usage.config;

import aiops.target.usage.quota.application.TokenQuotaService;
import aiops.target.usage.quota.domain.TokenQuotaRepository;
import aiops.target.usage.reservation.api.ModelUsageEventListener;
import aiops.target.usage.reservation.api.QuotaReservationExpirySweeper;
import aiops.target.usage.reservation.api.SqsModelUsageEventPoller;
import aiops.target.usage.reservation.application.ModelUsageService;
import aiops.target.usage.reservation.application.QuotaReservationService;
import aiops.target.usage.reservation.domain.ProcessedEventRepository;
import aiops.target.usage.reservation.domain.QuotaReservationRepository;
import io.micrometer.core.instrument.MeterRegistry;
import io.opentelemetry.api.trace.Tracer;
import java.net.URI;
import java.time.Clock;
import java.time.Duration;
import org.springframework.boot.context.properties.EnableConfigurationProperties;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.scheduling.annotation.EnableScheduling;
import org.springframework.scheduling.annotation.SchedulingConfigurer;
import org.springframework.scheduling.config.FixedDelayTask;
import org.springframework.transaction.support.TransactionOperations;
import software.amazon.awssdk.http.apache5.Apache5HttpClient;
import software.amazon.awssdk.regions.Region;
import software.amazon.awssdk.services.sqs.SqsClient;
import software.amazon.awssdk.services.sqs.SqsClientBuilder;

/** 유스케이스 조립: 저장소 포트 구현(JDBC), 트랜잭션, 시계, 설정값 주입, SQS 사용량 이벤트 소비자. */
@Configuration(proxyBeanMethods = false)
@EnableConfigurationProperties({UsageServiceProperties.class, UsageEventsProperties.class, AwsProperties.class})
@EnableScheduling
public class UsageServiceConfiguration {

    /** SQS 응답 수신 여유: long polling 대기 + 이 값 = socket timeout. */
    private static final Duration RECEIVE_MARGIN = Duration.ofSeconds(5);

    @Bean
    Clock clock() {
        return Clock.systemUTC();
    }

    @Bean
    QuotaReservationService quotaReservationService(
            QuotaReservationRepository reservations,
            TokenQuotaRepository tokenQuotas,
            TransactionOperations transactionOperations,
            Clock clock,
            UsageServiceProperties properties) {
        return new QuotaReservationService(
                reservations, tokenQuotas, transactionOperations, clock, properties.reservationTtl());
    }

    @Bean
    ModelUsageService modelUsageService(
            ProcessedEventRepository processedEvents,
            QuotaReservationRepository reservations,
            TokenQuotaRepository tokenQuotas,
            TransactionOperations transactionOperations,
            Clock clock) {
        return new ModelUsageService(processedEvents, reservations, tokenQuotas, transactionOperations, clock);
    }

    @Bean
    TokenQuotaService tokenQuotaService(TokenQuotaRepository tokenQuotas) {
        return new TokenQuotaService(tokenQuotas);
    }

    /** 소비 전용 SQS 클라이언트. socket·호출 상한 = long polling 대기 + 여유 (대기 중 timeout 오판 방지). */
    @Bean
    SqsClient sqsClient(AwsProperties aws, UsageEventsProperties usageEvents) {
        Duration callTimeout = usageEvents.consumer().waitTime().plus(RECEIVE_MARGIN);
        SqsClientBuilder builder = SqsClient.builder()
                .region(Region.of(aws.region()))
                .httpClientBuilder(Apache5HttpClient.builder()
                        .maxConnections(2)
                        .connectionTimeout(aws.connectTimeout())
                        .socketTimeout(callTimeout))
                .overrideConfiguration(c -> c.apiCallTimeout(callTimeout));
        if (aws.endpointUrl() != null && !aws.endpointUrl().isBlank()) {
            builder.endpointOverride(URI.create(aws.endpointUrl()));
        }
        return builder.build();
    }

    @Bean
    ModelUsageEventListener modelUsageEventListener(
            ModelUsageService modelUsageService, UsageEventsProperties usageEvents, MeterRegistry meterRegistry) {
        return new ModelUsageEventListener(modelUsageService, usageEvents.queueName(), meterRegistry);
    }

    @Bean
    SqsModelUsageEventPoller modelUsageEventPoller(
            SqsClient sqsClient,
            ModelUsageEventListener listener,
            UsageEventsProperties usageEvents,
            MeterRegistry meterRegistry,
            Tracer tracer) {
        UsageEventsProperties.Consumer consumer = usageEvents.consumer();
        return new SqsModelUsageEventPoller(
                sqsClient,
                usageEvents.queueName(),
                listener,
                new SqsModelUsageEventPoller.Settings(
                        consumer.waitTime(), consumer.maxMessages(), consumer.retryBackoff(), consumer.enabled()),
                meterRegistry,
                tracer);
    }

    @Bean
    QuotaReservationExpirySweeper quotaReservationExpirySweeper(
            QuotaReservationService quotaReservationService,
            UsageServiceProperties properties,
            MeterRegistry meterRegistry) {
        return new QuotaReservationExpirySweeper(
                quotaReservationService, properties.expirySweep().batchSize(), meterRegistry);
    }

    /** 만료 예약 정리 스케줄: 고정 지연, 첫 실행도 interval 이후 (테스트 컨텍스트 기동 직후 실행 회피). */
    @Bean
    SchedulingConfigurer quotaReservationExpirySchedule(
            QuotaReservationExpirySweeper sweeper, UsageServiceProperties properties) {
        Duration interval = properties.expirySweep().interval();
        return registrar -> registrar.addFixedDelayTask(new FixedDelayTask(sweeper::sweep, interval, interval));
    }
}
