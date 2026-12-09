package aiops.target.usage.config;

import aiops.target.shared.ssm.SsmClients;
import aiops.target.shared.ssm.SsmParameterStore;
import aiops.target.shared.ssm.SsmTimeouts;
import aiops.target.usage.quota.application.TokenQuotaService;
import aiops.target.usage.quota.domain.TokenQuotaRepository;
import aiops.target.usage.reservation.api.ModelUsageEventListener;
import aiops.target.usage.reservation.api.QuotaReservationExpirySweeper;
import aiops.target.usage.reservation.api.SqsModelUsageEventPoller;
import aiops.target.usage.reservation.api.SqsQueueDepthSampler;
import aiops.target.usage.reservation.application.ModelUsageService;
import aiops.target.usage.reservation.application.QuotaReservationService;
import aiops.target.usage.reservation.domain.ProcessedEventRepository;
import aiops.target.usage.reservation.domain.QuotaReservationRepository;
import io.micrometer.core.instrument.MeterRegistry;
import io.opentelemetry.api.trace.Tracer;
import java.net.URI;
import java.time.Clock;
import java.time.Duration;
import java.util.ArrayList;
import java.util.List;
import java.util.Optional;
import javax.sql.DataSource;
import org.springframework.beans.factory.ObjectProvider;
import org.springframework.boot.autoconfigure.condition.ConditionalOnBooleanProperty;
import org.springframework.boot.context.properties.EnableConfigurationProperties;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.scheduling.annotation.EnableScheduling;
import org.springframework.scheduling.annotation.SchedulingConfigurer;
import org.springframework.scheduling.concurrent.ThreadPoolTaskScheduler;
import org.springframework.scheduling.config.FixedDelayTask;
import org.springframework.transaction.support.TransactionOperations;
import software.amazon.awssdk.http.apache5.Apache5HttpClient;
import software.amazon.awssdk.regions.Region;
import software.amazon.awssdk.services.sqs.SqsClient;
import software.amazon.awssdk.services.sqs.SqsClientBuilder;
import software.amazon.awssdk.services.ssm.SsmClient;

/**
 * 유스케이스 조립: 저장소 포트 구현(JDBC), 트랜잭션, 시계, 설정값 주입, SQS 사용량 이벤트 소비자, SSM DB 풀 크기 주기 조회.
 *
 * <p>DB 풀 최대 크기: 기동 시 애플리케이션 속성({@code db-max-pool-size}), 실행 중 SSM 값 주기 반영 ({@link DbMaxPoolSizeRefresher}).
 * 예약 유효 시간: 기동 시 1회 SSM 조회 ({@link #reservationTtl}).
 */
@Configuration(proxyBeanMethods = false)
@EnableConfigurationProperties({
    UsageServiceProperties.class,
    UsageEventsProperties.class,
    AwsProperties.class,
    ParameterStoreProperties.class
})
@EnableScheduling
public class UsageServiceConfiguration {

    /** SQS 응답 수신 여유: long polling 대기 + 이 값 = socket timeout. */
    private static final Duration RECEIVE_MARGIN = Duration.ofSeconds(5);

    /** 앱 스케줄 작업 스레드 이름 접두사. */
    static final String SCHEDULING_THREAD_PREFIX = "usage-scheduling-";

    /**
     * 앱 스케줄 작업 스레드 수: 만료 예약 정리(DB) 1 + SSM 조회 1 + SQS 적체 표본 1 (DB 커넥션 대기 중에도 SSM 조회·적체 표본 진행. 소비 지연 원인 관측을 DB 장애가
     * 막지 않도록 작업마다 전용 스레드).
     */
    static final int SCHEDULING_POOL_SIZE = 3;

    /** 소비자 활성 설정 키. 적체 표본 추출은 소비자와 같은 SQS 접근 경로이므로 같은 키로 켠다. */
    static final String CONSUMER_ENABLED = "aiops.target.usage-events.consumer.enabled";

    /** 종료 시 진행 중 스케줄 작업 대기 상한. compose 정지 유예 10s 안쪽, SSM 호출 상한 2s 이상. */
    static final int SCHEDULING_AWAIT_TERMINATION_SECONDS = 5;

    /** SSM 주기 조회 활성 설정 키. */
    static final String PARAMETER_STORE_ENABLED = "aiops.target.parameter-store.enabled";

    /** 예약 유효 시간 SSM 파라미터 (기동 시 1회 조회). */
    static final String RESERVATION_TTL_PARAMETER = "/aiops/target/usage-service/reservation-ttl";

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
            UsageServiceProperties properties,
            ObjectProvider<SsmClient> ssmClient) {
        Optional<SsmParameterStore> parameterStore =
                Optional.ofNullable(ssmClient.getIfAvailable()).map(SsmParameterStore::new);
        return new QuotaReservationService(
                reservations,
                tokenQuotas,
                transactionOperations,
                clock,
                reservationTtl(properties.reservationTtl(), parameterStore));
    }

    /**
     * 예약 유효 시간: 기동 시 1회 SSM {@value #RESERVATION_TTL_PARAMETER} 조회, 부재·조회 실패·해석 불가 시 애플리케이션 속성. 값 변경 반영은 재시작
     * 필요 (실행 중 반영은 DB 풀 크기 한정).
     */
    static Duration reservationTtl(Duration fallback, Optional<SsmParameterStore> parameterStore) {
        return SsmTimeouts.resolve(
                RESERVATION_TTL_PARAMETER,
                fallback,
                parameterStore.flatMap(store -> store.findValue(RESERVATION_TTL_PARAMETER)));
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

    /** SQS 큐 적체 gauge (소비 큐·DLQ). 소비자가 켜진 경우만 생성 (ADR-0067). */
    @Bean
    @ConditionalOnBooleanProperty(CONSUMER_ENABLED)
    SqsQueueDepthSampler sqsQueueDepthSampler(
            SqsClient sqsClient, UsageEventsProperties usageEvents, MeterRegistry meterRegistry) {
        List<String> queueNames = new ArrayList<>(List.of(usageEvents.queueName()));
        if (usageEvents.deadLetterQueueName() != null
                && !usageEvents.deadLetterQueueName().isBlank()) {
            queueNames.add(usageEvents.deadLetterQueueName());
        }
        return new SqsQueueDepthSampler(
                sqsClient, queueNames, usageEvents.depth().callTimeout(), meterRegistry);
    }

    /** 적체 표본 추출 스케줄: 고정 지연, 첫 실행은 즉시 (기동 직후 시계열 확보. 실패는 NaN으로 흡수). */
    @Bean
    @ConditionalOnBooleanProperty(CONSUMER_ENABLED)
    SchedulingConfigurer sqsQueueDepthSchedule(
            SqsQueueDepthSampler sampler, UsageEventsProperties usageEvents, ThreadPoolTaskScheduler taskScheduler) {
        Duration interval = usageEvents.depth().interval();
        return registrar -> {
            registrar.setTaskScheduler(taskScheduler);
            registrar.addFixedDelayTask(new FixedDelayTask(sampler::sample, interval, Duration.ZERO));
        };
    }

    @Bean
    QuotaReservationExpirySweeper quotaReservationExpirySweeper(
            QuotaReservationService quotaReservationService,
            UsageServiceProperties properties,
            MeterRegistry meterRegistry) {
        return new QuotaReservationExpirySweeper(
                quotaReservationService, properties.expirySweep().batchSize(), meterRegistry);
    }

    /**
     * 앱 스케줄 작업(만료 예약 정리, SSM 조회) 전용 스케줄러. 장애 주입 만료 실행기({@code faultExpiryExecutor})와 분리: 이 빈이 없으면 Spring 스케줄링이
     * 유일한 {@code ScheduledExecutorService}인 주입 만료 실행기를 공유 → 커넥션 점유 중 정리 작업의 커넥션 대기가 주입 만료를 지연.
     *
     * <p>종료: 새 작업 중단, 진행 중 작업은 최대 {@value #SCHEDULING_AWAIT_TERMINATION_SECONDS}s 대기 후 강제 종료.
     */
    @Bean
    ThreadPoolTaskScheduler taskScheduler() {
        ThreadPoolTaskScheduler scheduler = new ThreadPoolTaskScheduler();
        scheduler.setPoolSize(SCHEDULING_POOL_SIZE);
        scheduler.setThreadNamePrefix(SCHEDULING_THREAD_PREFIX);
        scheduler.setRemoveOnCancelPolicy(true);
        scheduler.setWaitForTasksToCompleteOnShutdown(true);
        scheduler.setAwaitTerminationSeconds(SCHEDULING_AWAIT_TERMINATION_SECONDS);
        return scheduler;
    }

    /** 만료 예약 정리 스케줄: 고정 지연, 첫 실행도 interval 이후 (테스트 컨텍스트 기동 직후 실행 회피). 스케줄러 명시 지정. */
    @Bean
    SchedulingConfigurer quotaReservationExpirySchedule(
            QuotaReservationExpirySweeper sweeper,
            UsageServiceProperties properties,
            ThreadPoolTaskScheduler taskScheduler) {
        Duration interval = properties.expirySweep().interval();
        return registrar -> {
            registrar.setTaskScheduler(taskScheduler);
            registrar.addFixedDelayTask(new FixedDelayTask(sweeper::sweep, interval, interval));
        };
    }

    /** DB 커넥션 풀(HikariCP) 최대 크기 조회·변경. 장애 주입 점유 상한도 이 현재 값 기준. */
    @Bean
    DbConnectionPool dbConnectionPool(DataSource dataSource) {
        return DbConnectionPool.of(dataSource);
    }

    /** SSM 조회 전용 클라이언트 (연결·호출 상한 명시, 커넥션 2개). */
    @Bean
    @ConditionalOnBooleanProperty(PARAMETER_STORE_ENABLED)
    SsmClient ssmClient(AwsProperties aws, ParameterStoreProperties parameterStore) {
        return SsmClients.create(aws.region(), aws.endpointUrl(), aws.connectTimeout(), parameterStore.callTimeout());
    }

    @Bean
    @ConditionalOnBooleanProperty(PARAMETER_STORE_ENABLED)
    DbMaxPoolSizeRefresher dbMaxPoolSizeRefresher(SsmClient ssmClient, DbConnectionPool dbConnectionPool) {
        return new DbMaxPoolSizeRefresher(
                new SsmParameterStore(ssmClient), DbMaxPoolSizeRefresher.PARAMETER, dbConnectionPool);
    }

    /** DB 풀 크기 SSM 조회 스케줄: 고정 지연, 첫 실행도 interval 이후. */
    @Bean
    @ConditionalOnBooleanProperty(PARAMETER_STORE_ENABLED)
    SchedulingConfigurer dbMaxPoolSizeRefreshSchedule(
            DbMaxPoolSizeRefresher refresher,
            ParameterStoreProperties parameterStore,
            ThreadPoolTaskScheduler taskScheduler) {
        Duration interval = parameterStore.refreshInterval();
        return registrar -> {
            registrar.setTaskScheduler(taskScheduler);
            registrar.addFixedDelayTask(new FixedDelayTask(refresher::refresh, interval, interval));
        };
    }
}
