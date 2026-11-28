package aiops.target.usage.fault;

import aiops.target.usage.config.DbConnectionPool;
import io.micrometer.observation.ObservationPredicate;
import java.time.Clock;
import java.util.concurrent.ScheduledThreadPoolExecutor;
import java.util.concurrent.TimeUnit;
import javax.sql.DataSource;
import org.springframework.boot.autoconfigure.condition.ConditionalOnBooleanProperty;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.http.server.observation.ServerRequestObservationContext;

/**
 * 장애 주입 조립. {@link #ENABLED_PROPERTY}=true일 때만 등록 (기본 비활성, Compose 로컬 환경에서만 활성).
 *
 * <p>만료 작업 스레드: 데몬 스레드 1개 → JVM 종료를 막지 않음. 애플리케이션 종료 시 {@link DbConnectionHold#close()}가 보유 커넥션 반환.
 */
@Configuration(proxyBeanMethods = false)
@ConditionalOnBooleanProperty(FaultInjectionConfiguration.ENABLED_PROPERTY)
public class FaultInjectionConfiguration {

    /** 장애 주입 활성 설정 키. */
    public static final String ENABLED_PROPERTY = "aiops.target.usage-service.fault-injection.enabled";

    /** 주입 제어 요청 경로 접두사. HTTP 관측(지표·span) 제외 대상. */
    static final String ADMIN_PATH_PREFIX = "/admin/";

    /**
     * 주입 만료 전용 실행기. 앱 스케줄 작업은 {@code taskScheduler}(config 패키지)가 담당, 이 실행기 미공유 (DB 커넥션 대기 작업이 만료 반환을 지연하지
     * 않도록). 종료 시 대기 중 만료 작업 미실행·즉시 정지 (TTL 최대 30분 대기 방지).
     */
    @Bean(destroyMethod = "shutdownNow")
    ScheduledThreadPoolExecutor faultExpiryExecutor() {
        ScheduledThreadPoolExecutor executor = new ScheduledThreadPoolExecutor(1, task -> {
            Thread thread = new Thread(task, "fault-expiry");
            thread.setDaemon(true);
            return thread;
        });
        executor.setRemoveOnCancelPolicy(true);
        executor.setExecuteExistingDelayedTasksAfterShutdownPolicy(false);
        return executor;
    }

    @Bean(destroyMethod = "close")
    DbConnectionHold dbConnectionHold(
            DataSource dataSource,
            DbConnectionPool dbConnectionPool,
            Clock clock,
            ScheduledThreadPoolExecutor faultExpiryExecutor) {
        ExpiryScheduler scheduler =
                (task, delay) -> faultExpiryExecutor.schedule(task, delay.toNanos(), TimeUnit.NANOSECONDS);
        // 점유 상한: 요청 시점의 풀 최대 크기 (SSM 실행 중 변경 반영)
        return new DbConnectionHold(dataSource, dbConnectionPool::maximumPoolSize, clock, scheduler);
    }

    /** 주입 제어 요청({@code /admin/**})의 HTTP 서버 관측 제외: 지표({@code http.server.requests})·span에 주입 흔적 미기록 (R4). */
    @Bean
    ObservationPredicate faultAdminRequestObservationExclusion() {
        return (name, context) -> !(context instanceof ServerRequestObservationContext server
                && server.getCarrier().getRequestURI().startsWith(ADMIN_PATH_PREFIX));
    }
}
