package aiops.target.usage.reservation.infrastructure;

import aiops.target.usage.reservation.domain.EventId;
import aiops.target.usage.reservation.domain.ProcessedEventRepository;
import aiops.target.usage.reservation.domain.ReservationId;
import java.time.Instant;
import java.time.ZoneOffset;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Repository;

/**
 * {@code processed_event} 테이블 저장소. 중복 판정: {@code ON CONFLICT (event_id) DO NOTHING}의 갱신 행 수.
 *
 * <p>같은 {@code event_id} 동시 INSERT: 뒤 트랜잭션은 앞 트랜잭션 종료까지 대기, 앞 트랜잭션 커밋 시 0행·롤백 시 1행.
 */
@Repository
public class JdbcProcessedEventRepository implements ProcessedEventRepository {

    private final JdbcClient jdbcClient;

    public JdbcProcessedEventRepository(JdbcClient jdbcClient) {
        this.jdbcClient = jdbcClient;
    }

    @Override
    public boolean add(EventId eventId, String eventType, ReservationId reservationId, Instant processedAt) {
        return jdbcClient
                        .sql("""
                        INSERT INTO processed_event (event_id, event_type, reservation_id, processed_at)
                        VALUES (:eventId, :eventType, :reservationId, :processedAt)
                        ON CONFLICT (event_id) DO NOTHING
                        """)
                        .param("eventId", eventId.value())
                        .param("eventType", eventType)
                        .param("reservationId", reservationId.value())
                        .param("processedAt", processedAt.atOffset(ZoneOffset.UTC))
                        .update()
                == 1;
    }
}
