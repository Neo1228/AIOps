package aiops.target.usage.reservation.infrastructure;

import aiops.target.shared.kernel.IdempotencyKey;
import aiops.target.shared.telemetry.CurrentTrace;
import aiops.target.usage.quota.domain.TokenCount;
import aiops.target.usage.quota.domain.WorkspaceId;
import aiops.target.usage.reservation.domain.AgentRunId;
import aiops.target.usage.reservation.domain.QuotaReservation;
import aiops.target.usage.reservation.domain.QuotaReservationRepository;
import aiops.target.usage.reservation.domain.QuotaReservationStatus;
import aiops.target.usage.reservation.domain.ReservationId;
import java.sql.ResultSet;
import java.sql.SQLException;
import java.time.Instant;
import java.time.OffsetDateTime;
import java.time.ZoneOffset;
import java.util.List;
import java.util.Optional;
import java.util.UUID;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Repository;

/**
 * {@code quota_reservation}·{@code quota_reservation_status_history} 테이블 저장소.
 *
 * <p>상태 전이: {@code WHERE status = :from AND version = :version} 조건부 UPDATE (design-conventions §4). 멱등 키 중복: {@code ON
 * CONFLICT DO NOTHING}, 같은 키 동시 INSERT는 unique 인덱스 대기 후 0행.
 */
@Repository
public class JdbcQuotaReservationRepository implements QuotaReservationRepository {

    private static final String SELECT_COLUMNS = """
            SELECT reservation_id, workspace_id, run_id, idempotency_key, status, reserved_tokens, used_tokens,
                   recorded_tokens, expires_at, created_at, closed_at, version
            FROM quota_reservation
            """;

    private final JdbcClient jdbcClient;

    public JdbcQuotaReservationRepository(JdbcClient jdbcClient) {
        this.jdbcClient = jdbcClient;
    }

    @Override
    public Optional<QuotaReservation> findById(ReservationId id) {
        return jdbcClient
                .sql(SELECT_COLUMNS + "WHERE reservation_id = :id")
                .param("id", id.value())
                .query((rs, rowNum) -> QuotaReservationRow.from(rs).toDomain())
                .optional();
    }

    @Override
    public Optional<QuotaReservation> findByIdempotencyKey(IdempotencyKey idempotencyKey) {
        return jdbcClient
                .sql(SELECT_COLUMNS + "WHERE idempotency_key = :idempotencyKey")
                .param("idempotencyKey", idempotencyKey.value())
                .query((rs, rowNum) -> QuotaReservationRow.from(rs).toDomain())
                .optional();
    }

    @Override
    public boolean add(QuotaReservation reservation, String reason) {
        int inserted = jdbcClient
                .sql("""
                        INSERT INTO quota_reservation (
                            reservation_id, workspace_id, run_id, idempotency_key, status, reserved_tokens, used_tokens,
                            expires_at, created_at, closed_at, version)
                        VALUES (
                            :id, :workspaceId, :runId, :idempotencyKey, :status, :reservedTokens, :usedTokens,
                            :expiresAt, :createdAt, :closedAt, :version)
                        ON CONFLICT (idempotency_key) DO NOTHING
                        """)
                .param("id", reservation.id().value())
                .param("workspaceId", reservation.workspaceId().value())
                .param("runId", reservation.runId().value())
                .param("idempotencyKey", reservation.idempotencyKey().value())
                .param("status", reservation.status().name())
                .param("reservedTokens", reservation.reservedTokens().value())
                .param("usedTokens", reservation.usedTokens().value())
                .param("expiresAt", utc(reservation.expiresAt()))
                .param("createdAt", utc(reservation.createdAt()))
                .param(
                        "closedAt",
                        reservation
                                .closedAt()
                                .map(JdbcQuotaReservationRepository::utc)
                                .orElse(null))
                .param("version", reservation.version())
                .update();
        if (inserted == 0) {
            return false;
        }
        insertHistory(reservation.id(), null, reservation.status(), reason, reservation.createdAt());
        return true;
    }

    @Override
    public boolean update(QuotaReservation reservation, QuotaReservationStatus expectedStatus, String reason) {
        int updated = jdbcClient
                .sql("""
                        UPDATE quota_reservation
                        SET status = :status,
                            used_tokens = :usedTokens,
                            closed_at = :closedAt,
                            version = version + 1
                        WHERE reservation_id = :id
                          AND status = :expectedStatus
                          AND version = :version
                        """)
                .param("status", reservation.status().name())
                .param("usedTokens", reservation.usedTokens().value())
                .param(
                        "closedAt",
                        reservation
                                .closedAt()
                                .map(JdbcQuotaReservationRepository::utc)
                                .orElse(null))
                .param("id", reservation.id().value())
                .param("expectedStatus", expectedStatus.name())
                .param("version", reservation.version())
                .update();
        if (updated == 0) {
            return false;
        }
        Instant occurredAt = reservation
                .closedAt()
                .orElseThrow(
                        () -> new IllegalStateException("transition target must be terminal: " + reservation.status()));
        insertHistory(reservation.id(), expectedStatus, reservation.status(), reason, occurredAt);
        return true;
    }

    @Override
    public boolean updateUsage(QuotaReservation reservation) {
        return jdbcClient
                        .sql("""
                        UPDATE quota_reservation
                        SET used_tokens = :usedTokens,
                            recorded_tokens = :recordedTokens,
                            version = version + 1
                        WHERE reservation_id = :id
                          AND status = :status
                          AND version = :version
                        """)
                        .param("usedTokens", reservation.usedTokens().value())
                        .param("recordedTokens", reservation.recordedTokens().value())
                        .param("id", reservation.id().value())
                        .param("status", reservation.status().name())
                        .param("version", reservation.version())
                        .update()
                == 1;
    }

    @Override
    public List<ReservationId> listExpiredReservationIds(Instant now, int limit) {
        return jdbcClient
                .sql("""
                        SELECT reservation_id
                        FROM quota_reservation
                        WHERE status = 'RESERVED'
                          AND expires_at <= :now
                        ORDER BY expires_at
                        LIMIT :limit
                        FOR UPDATE SKIP LOCKED
                        """)
                .param("now", utc(now))
                .param("limit", limit)
                .query((rs, rowNum) -> new ReservationId(rs.getObject("reservation_id", UUID.class)))
                .list();
    }

    private void insertHistory(
            ReservationId id,
            QuotaReservationStatus from,
            QuotaReservationStatus to,
            String reason,
            Instant occurredAt) {
        jdbcClient
                .sql("""
                        INSERT INTO quota_reservation_status_history (
                            reservation_id, from_status, to_status, reason, occurred_at, trace_id)
                        VALUES (:id, :fromStatus, :toStatus, :reason, :occurredAt, :traceId)
                        """)
                .param("id", id.value())
                .param("fromStatus", from == null ? null : from.name())
                .param("toStatus", to.name())
                .param("reason", reason)
                .param("occurredAt", utc(occurredAt))
                .param("traceId", CurrentTrace.traceIdOrNull())
                .update();
    }

    private static OffsetDateTime utc(Instant instant) {
        return instant.atOffset(ZoneOffset.UTC);
    }

    /** {@code quota_reservation} 행 매핑. */
    private record QuotaReservationRow(
            UUID reservationId,
            UUID workspaceId,
            UUID runId,
            String idempotencyKey,
            String status,
            long reservedTokens,
            long usedTokens,
            long recordedTokens,
            OffsetDateTime expiresAt,
            OffsetDateTime createdAt,
            OffsetDateTime closedAt,
            long version) {

        static QuotaReservationRow from(ResultSet rs) throws SQLException {
            return new QuotaReservationRow(
                    rs.getObject("reservation_id", UUID.class),
                    rs.getObject("workspace_id", UUID.class),
                    rs.getObject("run_id", UUID.class),
                    rs.getString("idempotency_key"),
                    rs.getString("status"),
                    rs.getLong("reserved_tokens"),
                    rs.getLong("used_tokens"),
                    rs.getLong("recorded_tokens"),
                    rs.getObject("expires_at", OffsetDateTime.class),
                    rs.getObject("created_at", OffsetDateTime.class),
                    rs.getObject("closed_at", OffsetDateTime.class),
                    rs.getLong("version"));
        }

        QuotaReservation toDomain() {
            return QuotaReservation.restore(
                    new ReservationId(reservationId),
                    new WorkspaceId(workspaceId),
                    new AgentRunId(runId),
                    new IdempotencyKey(idempotencyKey),
                    QuotaReservationStatus.valueOf(status),
                    TokenCount.of(reservedTokens),
                    TokenCount.of(usedTokens),
                    TokenCount.of(recordedTokens),
                    expiresAt.toInstant(),
                    createdAt.toInstant(),
                    closedAt == null ? null : closedAt.toInstant(),
                    version);
        }
    }
}
