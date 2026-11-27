package aiops.target.llmgateway.invocation.application;

import aiops.target.llmgateway.invocation.domain.IdempotencyKey;
import aiops.target.llmgateway.invocation.domain.ModelInvocation;
import aiops.target.shared.web.IdempotencyKeyReusedException;
import aiops.target.shared.web.IdempotencyRequestInProgressException;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.util.Objects;
import java.util.Queue;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.ConcurrentLinkedQueue;
import java.util.function.Supplier;

/**
 * 멱등 키별 요청 본문과 결과의 프로세스 메모리 기록 (ADR-0006). 같은 키·같은 본문 → 저장 결과, 같은 키·다른 본문 → 거절, 첫 요청
 * 처리 중 → 거절.
 *
 * <p>보존 기간 경과 기록은 새 요청 시 삭제. 한계: 재시작 시 기록 소실, 인스턴스 간 미공유. 실패한 요청의 키는 즉시 해제 (재요청 허용).
 */
public final class InMemoryIdempotencyStore implements IdempotencyStore {

    private record Entry(InvokeModelCommand command, Instant recordedAt, ModelInvocation result) {}

    private record Recorded(IdempotencyKey key, Entry entry) {}

    private final ConcurrentHashMap<IdempotencyKey, Entry> entries = new ConcurrentHashMap<>();
    private final Queue<Recorded> recordedOrder = new ConcurrentLinkedQueue<>();
    private final Clock clock;
    private final Duration retention;

    public InMemoryIdempotencyStore(Clock clock, Duration retention) {
        this.clock = Objects.requireNonNull(clock, "clock must not be null");
        this.retention = Objects.requireNonNull(retention, "retention must not be null");
        if (retention.isNegative() || retention.isZero()) {
            throw new IllegalArgumentException("retention must be positive");
        }
    }

    /** 키의 첫 요청이면 action 실행 후 결과 기록, 재요청이면 기록 결과 반환. action 예외 시 키 해제 후 전파. */
    @Override
    public ModelInvocation execute(IdempotencyKey key, InvokeModelCommand command, Supplier<ModelInvocation> action) {
        Instant now = clock.instant();
        evictExpired(now);
        Entry placeholder = new Entry(command, now, null);
        Entry existing = entries.putIfAbsent(key, placeholder);
        if (existing != null) {
            return replay(key, command, existing);
        }
        recordedOrder.add(new Recorded(key, placeholder));
        ModelInvocation result;
        try {
            result = action.get();
        } catch (RuntimeException e) {
            entries.remove(key, placeholder);
            throw e;
        }
        Entry completed = new Entry(command, now, result);
        entries.replace(key, placeholder, completed);
        recordedOrder.add(new Recorded(key, completed));
        return result;
    }

    /** 현재 기록 수 (보존 기간 경과 기록 포함 가능). */
    @Override
    public int size() {
        return entries.size();
    }

    private static ModelInvocation replay(IdempotencyKey key, InvokeModelCommand command, Entry existing) {
        if (!existing.command().equals(command)) {
            throw new IdempotencyKeyReusedException(key);
        }
        if (existing.result() == null) {
            throw new IdempotencyRequestInProgressException(key);
        }
        return existing.result();
    }

    private void evictExpired(Instant now) {
        Instant threshold = now.minus(retention);
        for (Recorded head = recordedOrder.peek();
                head != null && head.entry().recordedAt().isBefore(threshold);
                head = recordedOrder.peek()) {
            if (recordedOrder.remove(head)) {
                entries.remove(head.key(), head.entry());
            }
        }
    }
}
