package aiops.target.usage.fault;

import java.time.Duration;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.Future;

/** 만료 작업 예약 기록 대역. 실제 대기 없이 테스트가 만료 시점을 직접 실행. */
final class RecordingExpiryScheduler implements ExpiryScheduler {

    private final List<Scheduled> scheduled = new ArrayList<>();

    @Override
    public synchronized Future<?> schedule(Runnable task, Duration delay) {
        Scheduled entry = new Scheduled(task, delay, new CompletableFuture<>());
        scheduled.add(entry);
        return entry.future();
    }

    synchronized List<Scheduled> scheduled() {
        return List.copyOf(scheduled);
    }

    synchronized Scheduled last() {
        return scheduled.getLast();
    }

    /**
     * @param task 예약 작업
     * @param delay 예약 지연
     * @param future 취소 확인용
     */
    record Scheduled(Runnable task, Duration delay, CompletableFuture<Void> future) {

        /** 만료 시점 도달 처리: 취소 여부와 무관하게 작업 실행 (지연 실행된 취소 작업의 무해성 확인용). */
        void fire() {
            task.run();
        }

        boolean cancelled() {
            return future.isCancelled();
        }
    }
}
