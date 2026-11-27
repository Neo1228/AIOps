package aiops.target.usage.reservation.infrastructure;

import aiops.target.usage.fixture.InMemoryTransactions;
import aiops.target.usage.reservation.domain.IdempotencyKey;
import aiops.target.usage.reservation.domain.QuotaReservation;
import aiops.target.usage.reservation.domain.QuotaReservationRepository;
import aiops.target.usage.reservation.domain.QuotaReservationStatus;
import aiops.target.usage.reservation.domain.ReservationId;
import java.time.Instant;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Optional;

/**
 * 테스트 대역: 메모리 쿼터 예약 저장소. JDBC 구현과 같은 조건부 갱신 의미(status·version 비교) 적용.
 *
 * <p>저장·조회 시 사본 사용: 호출자의 엔티티 변경이 {@link #update} 없이 저장 상태에 반영되지 않는 DB 의미 재현.
 */
public final class InMemoryQuotaReservationRepository
        implements QuotaReservationRepository, InMemoryTransactions.Participant {

    /** 전이 이력 한 행. from = null이면 생성. */
    public record StatusChange(
            ReservationId reservationId, QuotaReservationStatus from, QuotaReservationStatus to, String reason) {}

    private Map<ReservationId, QuotaReservation> rows = new LinkedHashMap<>();
    private List<StatusChange> history = new ArrayList<>();

    @Override
    public Optional<QuotaReservation> findById(ReservationId id) {
        return Optional.ofNullable(rows.get(id)).map(r -> copy(r, r.version()));
    }

    @Override
    public Optional<QuotaReservation> findByIdempotencyKey(IdempotencyKey idempotencyKey) {
        return rows.values().stream()
                .filter(r -> r.idempotencyKey().equals(idempotencyKey))
                .findFirst()
                .map(r -> copy(r, r.version()));
    }

    @Override
    public boolean add(QuotaReservation reservation, String reason) {
        if (findByIdempotencyKey(reservation.idempotencyKey()).isPresent()) {
            return false;
        }
        rows.put(reservation.id(), copy(reservation, 0));
        history.add(new StatusChange(reservation.id(), null, reservation.status(), reason));
        return true;
    }

    @Override
    public boolean update(QuotaReservation reservation, QuotaReservationStatus expectedStatus, String reason) {
        QuotaReservation stored = rows.get(reservation.id());
        if (stored == null || stored.status() != expectedStatus || stored.version() != reservation.version()) {
            return false;
        }
        rows.put(reservation.id(), copy(reservation, stored.version() + 1));
        history.add(new StatusChange(reservation.id(), expectedStatus, reservation.status(), reason));
        return true;
    }

    @Override
    public boolean updateUsage(QuotaReservation reservation) {
        QuotaReservation stored = rows.get(reservation.id());
        if (stored == null || stored.status() != reservation.status() || stored.version() != reservation.version()) {
            return false;
        }
        rows.put(reservation.id(), copy(reservation, stored.version() + 1));
        return true;
    }

    /** 동시 갱신 재현: 저장 행의 버전만 증가 (다른 트랜잭션의 선행 커밋). */
    public void bumpVersion(ReservationId id) {
        QuotaReservation stored = rows.get(id);
        rows.put(id, copy(stored, stored.version() + 1));
    }

    @Override
    public List<ReservationId> listExpiredReservationIds(Instant now, int limit) {
        return rows.values().stream()
                .filter(r -> r.status() == QuotaReservationStatus.RESERVED
                        && !r.expiresAt().isAfter(now))
                .sorted(Comparator.comparing(QuotaReservation::expiresAt))
                .limit(limit)
                .map(QuotaReservation::id)
                .toList();
    }

    public List<StatusChange> history() {
        return List.copyOf(history);
    }

    public int size() {
        return rows.size();
    }

    @Override
    public Object snapshot() {
        return new Object[] {new LinkedHashMap<>(rows), new ArrayList<>(history)};
    }

    @Override
    @SuppressWarnings("unchecked")
    public void restore(Object snapshot) {
        Object[] parts = (Object[]) snapshot;
        rows = new LinkedHashMap<>((Map<ReservationId, QuotaReservation>) parts[0]);
        history = new ArrayList<>((List<StatusChange>) parts[1]);
    }

    private static QuotaReservation copy(QuotaReservation r, long version) {
        return QuotaReservation.restore(
                r.id(),
                r.workspaceId(),
                r.runId(),
                r.idempotencyKey(),
                r.status(),
                r.reservedTokens(),
                r.usedTokens(),
                r.recordedTokens(),
                r.expiresAt(),
                r.createdAt(),
                r.closedAt().orElse(null),
                version);
    }
}
