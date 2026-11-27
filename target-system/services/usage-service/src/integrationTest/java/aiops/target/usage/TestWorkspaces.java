package aiops.target.usage;

import aiops.target.usage.quota.domain.WorkspaceId;
import java.time.OffsetDateTime;
import java.time.ZoneOffset;
import java.util.ArrayList;
import java.util.List;
import java.util.UUID;
import org.springframework.jdbc.core.simple.JdbcClient;

/** 테스트 전용 무작위 워크스페이스 생성·정리. 실험 시드(V2)와 같은 DB 공유 → 고정 ID 미사용. */
public final class TestWorkspaces {

    private static final OffsetDateTime PERIOD_START = OffsetDateTime.of(2026, 1, 1, 0, 0, 0, 0, ZoneOffset.UTC);

    private final JdbcClient jdbcClient;
    private final List<WorkspaceId> created = new ArrayList<>();

    public TestWorkspaces(JdbcClient jdbcClient) {
        this.jdbcClient = jdbcClient;
    }

    public WorkspaceId create(long limitTokens) {
        WorkspaceId workspaceId = new WorkspaceId(UUID.randomUUID());
        jdbcClient
                .sql("""
                        INSERT INTO token_quota (workspace_id, period_start, period_end, limit_tokens)
                        VALUES (:workspaceId, :periodStart, :periodEnd, :limitTokens)
                        """)
                .param("workspaceId", workspaceId.value())
                .param("periodStart", PERIOD_START)
                .param("periodEnd", PERIOD_START.plusYears(1))
                .param("limitTokens", limitTokens)
                .update();
        created.add(workspaceId);
        return workspaceId;
    }

    /** 생성한 워크스페이스의 처리 이벤트·이력·예약·쿼터 행 삭제. */
    public void deleteAll() {
        for (WorkspaceId workspaceId : created) {
            jdbcClient.sql("""
                            DELETE FROM processed_event
                            WHERE reservation_id IN (
                                SELECT reservation_id FROM quota_reservation WHERE workspace_id = :workspaceId)
                            """).param("workspaceId", workspaceId.value()).update();
            jdbcClient.sql("""
                            DELETE FROM quota_reservation_status_history
                            WHERE reservation_id IN (
                                SELECT reservation_id FROM quota_reservation WHERE workspace_id = :workspaceId)
                            """).param("workspaceId", workspaceId.value()).update();
            jdbcClient
                    .sql("DELETE FROM quota_reservation WHERE workspace_id = :workspaceId")
                    .param("workspaceId", workspaceId.value())
                    .update();
            jdbcClient
                    .sql("DELETE FROM token_quota WHERE workspace_id = :workspaceId")
                    .param("workspaceId", workspaceId.value())
                    .update();
        }
        created.clear();
    }
}
