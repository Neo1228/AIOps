package aiops.target.usage.fault;

import java.time.Duration;
import java.util.concurrent.Future;

/** 주입 만료 작업 예약 (시간 경계, design-conventions §3.3 (a)). 운영: 데몬 스레드 1개 {@code ScheduledExecutorService}. */
@FunctionalInterface
public interface ExpiryScheduler {

    /** {@code delay} 경과 후 {@code task} 1회 실행. 반환값 취소 시 미실행. */
    Future<?> schedule(Runnable task, Duration delay);
}
