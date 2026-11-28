package aiops.target.usage.config;

import static org.assertj.core.api.Assertions.assertThat;

import aiops.target.usage.fault.FaultInjectionConfiguration;
import java.time.Duration;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.ScheduledThreadPoolExecutor;
import java.util.concurrent.TimeUnit;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.context.TestConfiguration;
import org.springframework.context.annotation.Bean;
import org.springframework.scheduling.annotation.SchedulingConfigurer;
import org.springframework.scheduling.config.FixedDelayTask;

/**
 * 앱 스케줄 작업 스레드 분리: 장애 주입 활성(주입 만료 실행기 {@code fault-expiry} 존재) 상태에서도 스케줄 작업은 {@code usage-scheduling-} 스레드에서
 * 실행.
 *
 * <p>DB 비의존 실행 (FaultInjectionObservationTests와 같은 설정). 기록용 스케줄 작업 1건을 같은 등록기에 추가해 실제 실행 스레드 확인.
 */
@SpringBootTest(
        properties = {
            "spring.flyway.enabled=false",
            "management.health.db.enabled=false",
            "aiops.target.usage-events.consumer.enabled=false",
            "aiops.target.parameter-store.enabled=false",
            "aiops.target.usage-service.expiry-sweep.interval=1h",
            FaultInjectionConfiguration.ENABLED_PROPERTY + "=true"
        })
class SchedulingThreadTests {

    static final CompletableFuture<String> SCHEDULED_THREAD = new CompletableFuture<>();

    @Autowired
    ScheduledThreadPoolExecutor faultExpiryExecutor;

    @Test
    void scheduledTasksRunOnApplicationSchedulerInsteadOfFaultExpiryExecutor() throws Exception {
        String threadName = SCHEDULED_THREAD.get(5, TimeUnit.SECONDS);

        assertThat(faultExpiryExecutor).isNotNull();
        assertThat(threadName).startsWith(UsageServiceConfiguration.SCHEDULING_THREAD_PREFIX);
        assertThat(threadName).isNotEqualTo("fault-expiry");
    }

    @TestConfiguration(proxyBeanMethods = false)
    static class RecordingScheduleConfiguration {

        @Bean
        SchedulingConfigurer threadRecordingSchedule() {
            Duration delay = Duration.ofMillis(10);
            return registrar -> registrar.addFixedDelayTask(new FixedDelayTask(
                    () -> SCHEDULED_THREAD.complete(Thread.currentThread().getName()), delay, delay));
        }
    }
}
