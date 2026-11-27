package aiops.target.usage.reservation.infrastructure;

import aiops.target.usage.fixture.InMemoryTransactions;
import aiops.target.usage.reservation.domain.EventId;
import aiops.target.usage.reservation.domain.ProcessedEventRepository;
import aiops.target.usage.reservation.domain.ReservationId;
import java.time.Instant;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.Optional;

/** 테스트 대역: 메모리 처리 이벤트 기록. JDBC 구현과 같은 중복 판정(같은 event_id → false). 실패 주입 지원. */
public final class InMemoryProcessedEventRepository
        implements ProcessedEventRepository, InMemoryTransactions.Participant {

    private Map<EventId, ReservationId> rows = new LinkedHashMap<>();
    private RuntimeException nextFailure;

    @Override
    public boolean add(EventId eventId, String eventType, ReservationId reservationId, Instant processedAt) {
        if (nextFailure != null) {
            RuntimeException failure = nextFailure;
            nextFailure = null;
            throw failure;
        }
        return rows.putIfAbsent(eventId, reservationId) == null;
    }

    /** 다음 {@link #add} 1회의 예외 지정 (DB 장애 재현). */
    public void failNextAdd(RuntimeException failure) {
        this.nextFailure = failure;
    }

    public Optional<ReservationId> find(EventId eventId) {
        return Optional.ofNullable(rows.get(eventId));
    }

    public int size() {
        return rows.size();
    }

    @Override
    public Object snapshot() {
        return new LinkedHashMap<>(rows);
    }

    @Override
    @SuppressWarnings("unchecked")
    public void restore(Object snapshot) {
        rows = new LinkedHashMap<>((Map<EventId, ReservationId>) snapshot);
    }
}
