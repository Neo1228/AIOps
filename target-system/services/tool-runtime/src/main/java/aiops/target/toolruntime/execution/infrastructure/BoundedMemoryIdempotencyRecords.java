package aiops.target.toolruntime.execution.infrastructure;

import aiops.target.toolruntime.execution.domain.IdempotencyKey;
import aiops.target.toolruntime.execution.domain.IdempotencyRecord;
import aiops.target.toolruntime.execution.domain.IdempotencyRecords;
import aiops.target.toolruntime.execution.domain.ToolExecution;
import aiops.target.toolruntime.execution.domain.ToolExecutionRequest;
import java.time.Duration;
import java.time.Instant;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.Optional;

/**
 * 프로세스 메모리 멱등 기록. 재기동 시 유실, 인스턴스 간 미공유 (Phase 0 단일 인스턴스, 툴 부수 효과 부재 전제).
 *
 * <p>상한: 항목 수 {@code maxEntries} 초과 시 가장 오래된 기록부터 제거, 기록마다 마지막 갱신 후 {@code ttl} 경과 시 만료.
 */
public class BoundedMemoryIdempotencyRecords implements IdempotencyRecords {

    private final Duration ttl;
    private final Map<IdempotencyKey, Entry> entries;

    public BoundedMemoryIdempotencyRecords(int maxEntries, Duration ttl) {
        if (maxEntries < 1) {
            throw new IllegalArgumentException("maxEntries must be positive");
        }
        this.ttl = ttl;
        this.entries = new LinkedHashMap<>(16, 0.75f, false) {
            private static final long serialVersionUID = 1L;

            @Override
            protected boolean removeEldestEntry(Map.Entry<IdempotencyKey, Entry> eldest) {
                return size() > maxEntries;
            }
        };
    }

    @Override
    public synchronized Optional<IdempotencyRecord> claim(
            IdempotencyKey key, ToolExecutionRequest request, Instant now) {
        Entry entry = entries.get(key);
        if (entry != null && now.isBefore(entry.expiresAt())) {
            return Optional.of(entry.record());
        }
        entries.remove(key);
        entries.put(key, new Entry(IdempotencyRecord.inProgress(request), now.plus(ttl)));
        return Optional.empty();
    }

    @Override
    public synchronized void complete(IdempotencyKey key, ToolExecution execution, Instant now) {
        Entry entry = entries.get(key);
        if (entry != null) {
            entries.put(key, new Entry(new IdempotencyRecord(entry.record().request(), execution), now.plus(ttl)));
        }
    }

    @Override
    public synchronized void release(IdempotencyKey key) {
        entries.remove(key);
    }

    synchronized int size() {
        return entries.size();
    }

    private record Entry(IdempotencyRecord record, Instant expiresAt) {}
}
