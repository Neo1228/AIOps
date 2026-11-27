package aiops.target.usage.quota.infrastructure;

import aiops.target.usage.quota.domain.TokenCount;
import aiops.target.usage.quota.domain.TokenQuota;
import aiops.target.usage.quota.domain.TokenQuotaRepository;
import aiops.target.usage.quota.domain.WorkspaceId;
import java.sql.ResultSet;
import java.sql.SQLException;
import java.time.Instant;
import java.time.OffsetDateTime;
import java.time.ZoneOffset;
import java.util.Optional;
import java.util.UUID;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Repository;

/**
 * {@code token_quota} 테이블 저장소. 예약량 가산은 잔여량 술어를 포함한 UPDATE 1회 (ADR-0004).
 *
 * <p>잔여량 술어 {@code limit_tokens - used_tokens - reserved_tokens >= :requested}는 {@link TokenQuota#canReserve}와 같은 규칙.
 * READ COMMITTED에서도 행 잠금 대기 후 갱신된 행 기준으로 술어 재평가 → 동시 예약의 한도 초과 불가.
 */
@Repository
public class JdbcTokenQuotaRepository implements TokenQuotaRepository {

    private final JdbcClient jdbcClient;

    public JdbcTokenQuotaRepository(JdbcClient jdbcClient) {
        this.jdbcClient = jdbcClient;
    }

    @Override
    public Optional<TokenQuota> findByWorkspaceId(WorkspaceId workspaceId) {
        return jdbcClient
                .sql("""
                        SELECT workspace_id, period_start, period_end, limit_tokens, used_tokens, reserved_tokens
                        FROM token_quota
                        WHERE workspace_id = :workspaceId
                        """)
                .param("workspaceId", workspaceId.value())
                .query((rs, rowNum) -> TokenQuotaRow.from(rs).toDomain())
                .optional();
    }

    @Override
    public boolean reserveTokens(WorkspaceId workspaceId, TokenCount requested, Instant now) {
        int updated = jdbcClient
                .sql("""
                        UPDATE token_quota
                        SET reserved_tokens = reserved_tokens + :requested,
                            version = version + 1,
                            updated_at = :now
                        WHERE workspace_id = :workspaceId
                          AND limit_tokens - used_tokens - reserved_tokens >= :requested
                        """)
                .param("requested", requested.value())
                .param("now", utc(now))
                .param("workspaceId", workspaceId.value())
                .update();
        return updated == 1;
    }

    @Override
    public void captureTokens(WorkspaceId workspaceId, TokenCount reserved, TokenCount used, Instant now) {
        int updated = jdbcClient
                .sql("""
                        UPDATE token_quota
                        SET reserved_tokens = reserved_tokens - :reserved,
                            used_tokens = used_tokens + :used,
                            version = version + 1,
                            updated_at = :now
                        WHERE workspace_id = :workspaceId
                        """)
                .param("reserved", reserved.value())
                .param("used", used.value())
                .param("now", utc(now))
                .param("workspaceId", workspaceId.value())
                .update();
        requireSingleRow(updated, workspaceId);
    }

    @Override
    public void releaseTokens(WorkspaceId workspaceId, TokenCount reserved, Instant now) {
        int updated = jdbcClient
                .sql("""
                        UPDATE token_quota
                        SET reserved_tokens = reserved_tokens - :reserved,
                            version = version + 1,
                            updated_at = :now
                        WHERE workspace_id = :workspaceId
                        """)
                .param("reserved", reserved.value())
                .param("now", utc(now))
                .param("workspaceId", workspaceId.value())
                .update();
        requireSingleRow(updated, workspaceId);
    }

    @Override
    public void addUsedTokens(WorkspaceId workspaceId, TokenCount used, Instant now) {
        int updated = jdbcClient
                .sql("""
                        UPDATE token_quota
                        SET used_tokens = used_tokens + :used,
                            version = version + 1,
                            updated_at = :now
                        WHERE workspace_id = :workspaceId
                        """)
                .param("used", used.value())
                .param("now", utc(now))
                .param("workspaceId", workspaceId.value())
                .update();
        requireSingleRow(updated, workspaceId);
    }

    private static void requireSingleRow(int updated, WorkspaceId workspaceId) {
        if (updated != 1) {
            throw new IllegalStateException("token_quota row missing for workspace " + workspaceId);
        }
    }

    private static OffsetDateTime utc(Instant instant) {
        return instant.atOffset(ZoneOffset.UTC);
    }

    /** {@code token_quota} 행 매핑. */
    private record TokenQuotaRow(
            UUID workspaceId,
            OffsetDateTime periodStart,
            OffsetDateTime periodEnd,
            long limitTokens,
            long usedTokens,
            long reservedTokens) {

        static TokenQuotaRow from(ResultSet rs) throws SQLException {
            return new TokenQuotaRow(
                    rs.getObject("workspace_id", UUID.class),
                    rs.getObject("period_start", OffsetDateTime.class),
                    rs.getObject("period_end", OffsetDateTime.class),
                    rs.getLong("limit_tokens"),
                    rs.getLong("used_tokens"),
                    rs.getLong("reserved_tokens"));
        }

        TokenQuota toDomain() {
            return new TokenQuota(
                    new WorkspaceId(workspaceId),
                    periodStart.toInstant(),
                    periodEnd.toInstant(),
                    TokenCount.of(limitTokens),
                    TokenCount.of(usedTokens),
                    TokenCount.of(reservedTokens));
        }
    }
}
