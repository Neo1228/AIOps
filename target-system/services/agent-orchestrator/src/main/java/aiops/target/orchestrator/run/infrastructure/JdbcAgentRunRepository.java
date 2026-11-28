package aiops.target.orchestrator.run.infrastructure;

import aiops.target.orchestrator.agent.domain.AgentId;
import aiops.target.orchestrator.run.domain.AgentRun;
import aiops.target.orchestrator.run.domain.AgentRunId;
import aiops.target.orchestrator.run.domain.AgentRunIncompleteReason;
import aiops.target.orchestrator.run.domain.AgentRunRepository;
import aiops.target.orchestrator.run.domain.AgentRunStatus;
import aiops.target.orchestrator.run.domain.AgentStep;
import aiops.target.orchestrator.run.domain.AgentStepId;
import aiops.target.orchestrator.run.domain.AgentStepKind;
import aiops.target.orchestrator.run.domain.AgentStepStatus;
import aiops.target.orchestrator.run.domain.ConversationId;
import aiops.target.orchestrator.run.domain.ErrorDetail;
import aiops.target.orchestrator.run.domain.MessageId;
import aiops.target.orchestrator.run.domain.ReservationId;
import aiops.target.orchestrator.run.domain.TokenUsage;
import aiops.target.orchestrator.run.domain.WorkspaceId;
import aiops.target.shared.kernel.IdempotencyKey;
import aiops.target.shared.telemetry.CurrentTrace;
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
 * {@code agent_run}·{@code agent_step}과 상태 이력 테이블 저장소.
 *
 * <p>Run 전이: {@code WHERE status = :expected AND version = :expectedVersion} 조건부 UPDATE (design-conventions §4). 멱등 키
 * 중복: {@code ON CONFLICT DO NOTHING}, 같은 키 동시 INSERT는 unique 인덱스 대기 후 0행.
 */
@Repository
public class JdbcAgentRunRepository implements AgentRunRepository {

    private static final String SELECT_RUN = """
            SELECT run_id, workspace_id, agent_id, conversation_id, message_id, idempotency_key, request_fingerprint,
                   status, incomplete_reason, error_code, error_message, reservation_id, output, created_at,
                   completed_at, updated_at, version
            FROM agent_run
            """;

    private final JdbcClient jdbcClient;

    public JdbcAgentRunRepository(JdbcClient jdbcClient) {
        this.jdbcClient = jdbcClient;
    }

    @Override
    public Optional<AgentRun> findById(AgentRunId id) {
        return jdbcClient
                .sql(SELECT_RUN + "WHERE run_id = :id")
                .param("id", id.value())
                .query((rs, rowNum) -> AgentRunRow.from(rs))
                .optional()
                .map(row -> row.toDomain(listSteps(row.runId())));
    }

    @Override
    public Optional<AgentRun> findByIdempotencyKey(IdempotencyKey idempotencyKey) {
        return jdbcClient
                .sql(SELECT_RUN + "WHERE idempotency_key = :idempotencyKey")
                .param("idempotencyKey", idempotencyKey.value())
                .query((rs, rowNum) -> AgentRunRow.from(rs))
                .optional()
                .map(row -> row.toDomain(listSteps(row.runId())));
    }

    @Override
    public List<AgentRunId> listOutcomeUnknownRunIds(Instant updatedBefore, int limit) {
        return jdbcClient
                .sql("""
                        SELECT run_id
                        FROM agent_run
                        WHERE status = :status
                          AND updated_at <= :updatedBefore
                        ORDER BY updated_at, run_id
                        LIMIT :limit
                        """)
                .param("status", AgentRunStatus.OUTCOME_UNKNOWN.name())
                .param("updatedBefore", utc(updatedBefore))
                .param("limit", limit)
                .query((rs, rowNum) -> new AgentRunId(rs.getObject("run_id", UUID.class)))
                .list();
    }

    @Override
    public long countOutcomeUnknownRuns() {
        // 부분 인덱스 agent_run_outcome_unknown_idx(WHERE status = 'OUTCOME_UNKNOWN') 사용
        return jdbcClient
                .sql("SELECT count(*) FROM agent_run WHERE status = :status")
                .param("status", AgentRunStatus.OUTCOME_UNKNOWN.name())
                .query(Long.class)
                .single();
    }

    @Override
    public boolean add(AgentRun run, String reason) {
        int inserted = jdbcClient
                .sql("""
                        INSERT INTO agent_run (
                            run_id, workspace_id, agent_id, conversation_id, message_id, idempotency_key,
                            request_fingerprint, status, created_at, updated_at, version)
                        VALUES (
                            :id, :workspaceId, :agentId, :conversationId, :messageId, :idempotencyKey,
                            :requestFingerprint, :status, :createdAt, :updatedAt, :version)
                        ON CONFLICT (idempotency_key) DO NOTHING
                        """)
                .param("id", run.id().value())
                .param("workspaceId", run.workspaceId().value())
                .param("agentId", run.agentId().value())
                .param("conversationId", run.conversationId().value())
                .param("messageId", run.messageId().value())
                .param("idempotencyKey", run.idempotencyKey().value())
                .param("requestFingerprint", run.requestFingerprint())
                .param("status", run.status().name())
                .param("createdAt", utc(run.createdAt()))
                .param("updatedAt", utc(run.updatedAt()))
                .param("version", run.version())
                .update();
        if (inserted == 0) {
            return false;
        }
        insertRunHistory(run.id(), null, run.status(), reason, run.createdAt());
        return true;
    }

    @Override
    public boolean update(AgentRun run, AgentRunStatus expectedStatus, String reason) {
        int updated = jdbcClient
                .sql("""
                        UPDATE agent_run
                        SET status = :status,
                            incomplete_reason = :incompleteReason,
                            error_code = :errorCode,
                            error_message = :errorMessage,
                            reservation_id = :reservationId,
                            output = :output,
                            completed_at = :completedAt,
                            updated_at = :updatedAt,
                            version = :version
                        WHERE run_id = :id
                          AND status = :expectedStatus
                          AND version = :expectedVersion
                        """)
                .param("status", run.status().name())
                .param(
                        "incompleteReason",
                        run.incompleteReason().map(Enum::name).orElse(null))
                .param("errorCode", run.error().map(ErrorDetail::code).orElse(null))
                .param("errorMessage", run.error().map(ErrorDetail::message).orElse(null))
                .param(
                        "reservationId",
                        run.reservationId().map(ReservationId::value).orElse(null))
                .param("output", run.output().orElse(null))
                .param(
                        "completedAt",
                        run.completedAt().map(JdbcAgentRunRepository::utc).orElse(null))
                .param("updatedAt", utc(run.updatedAt()))
                .param("version", run.version())
                .param("id", run.id().value())
                .param("expectedStatus", expectedStatus.name())
                .param("expectedVersion", run.version() - 1)
                .update();
        if (updated == 0) {
            return false;
        }
        if (expectedStatus != run.status()) {
            insertRunHistory(run.id(), expectedStatus, run.status(), reason, run.updatedAt());
        }
        return true;
    }

    @Override
    public void addStep(AgentStep step, String reason) {
        jdbcClient
                .sql("""
                        INSERT INTO agent_step (
                            step_id, run_id, sequence, kind, status, model, tool_name, tool_call_id, invocation_id,
                            input_tokens, output_tokens, error_code, error_message, started_at, completed_at)
                        VALUES (
                            :id, :runId, :sequence, :kind, :status, :model, :toolName, :toolCallId, :invocationId,
                            :inputTokens, :outputTokens, :errorCode, :errorMessage, :startedAt, :completedAt)
                        """)
                .param("id", step.id().value())
                .param("runId", step.runId().value())
                .param("sequence", step.sequence())
                .param("kind", step.kind().name())
                .param("status", step.status().name())
                .param("model", step.model().orElse(null))
                .param("toolName", step.toolName().orElse(null))
                .param("toolCallId", step.toolCallId().orElse(null))
                .param("invocationId", step.invocationId().orElse(null))
                .param("inputTokens", step.usage().inputTokens())
                .param("outputTokens", step.usage().outputTokens())
                .param("errorCode", step.error().map(ErrorDetail::code).orElse(null))
                .param("errorMessage", step.error().map(ErrorDetail::message).orElse(null))
                .param("startedAt", utc(step.startedAt()))
                .param(
                        "completedAt",
                        step.completedAt().map(JdbcAgentRunRepository::utc).orElse(null))
                .update();
        insertStepHistory(step.id(), null, step.status(), reason, step.startedAt());
    }

    @Override
    public boolean updateStep(AgentStep step, AgentStepStatus expectedStatus, String reason) {
        int updated = jdbcClient
                .sql("""
                        UPDATE agent_step
                        SET status = :status,
                            model = :model,
                            invocation_id = :invocationId,
                            input_tokens = :inputTokens,
                            output_tokens = :outputTokens,
                            error_code = :errorCode,
                            error_message = :errorMessage,
                            completed_at = :completedAt
                        WHERE step_id = :id
                          AND status = :expectedStatus
                        """)
                .param("status", step.status().name())
                .param("model", step.model().orElse(null))
                .param("invocationId", step.invocationId().orElse(null))
                .param("inputTokens", step.usage().inputTokens())
                .param("outputTokens", step.usage().outputTokens())
                .param("errorCode", step.error().map(ErrorDetail::code).orElse(null))
                .param("errorMessage", step.error().map(ErrorDetail::message).orElse(null))
                .param(
                        "completedAt",
                        step.completedAt().map(JdbcAgentRunRepository::utc).orElse(null))
                .param("id", step.id().value())
                .param("expectedStatus", expectedStatus.name())
                .update();
        if (updated == 0) {
            return false;
        }
        insertStepHistory(
                step.id(),
                expectedStatus,
                step.status(),
                reason,
                step.completedAt().orElseGet(step::startedAt));
        return true;
    }

    private List<AgentStep> listSteps(UUID runId) {
        return jdbcClient
                .sql("""
                        SELECT step_id, run_id, sequence, kind, status, model, tool_name, tool_call_id, invocation_id,
                               input_tokens, output_tokens, error_code, error_message, started_at, completed_at
                        FROM agent_step
                        WHERE run_id = :runId
                        ORDER BY sequence
                        """)
                .param("runId", runId)
                .query((rs, rowNum) -> toStep(rs))
                .list();
    }

    private void insertRunHistory(
            AgentRunId id, AgentRunStatus from, AgentRunStatus to, String reason, Instant occurredAt) {
        jdbcClient
                .sql("""
                        INSERT INTO agent_run_status_history (run_id, from_status, to_status, reason, occurred_at, trace_id)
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

    private void insertStepHistory(
            AgentStepId id, AgentStepStatus from, AgentStepStatus to, String reason, Instant occurredAt) {
        jdbcClient
                .sql("""
                        INSERT INTO agent_step_status_history (step_id, from_status, to_status, reason, occurred_at, trace_id)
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

    private static AgentStep toStep(ResultSet rs) throws SQLException {
        return AgentStep.restore(
                new AgentStepId(rs.getObject("step_id", UUID.class)),
                new AgentRunId(rs.getObject("run_id", UUID.class)),
                rs.getInt("sequence"),
                AgentStepKind.valueOf(rs.getString("kind")),
                AgentStepStatus.valueOf(rs.getString("status")),
                rs.getString("model"),
                rs.getString("tool_name"),
                rs.getString("tool_call_id"),
                rs.getObject("invocation_id", UUID.class),
                new TokenUsage(rs.getLong("input_tokens"), rs.getLong("output_tokens")),
                error(rs.getString("error_code"), rs.getString("error_message")),
                instant(rs.getObject("started_at", OffsetDateTime.class)),
                instant(rs.getObject("completed_at", OffsetDateTime.class)));
    }

    private static ErrorDetail error(String code, String message) {
        return code == null ? null : new ErrorDetail(code, message);
    }

    private static Instant instant(OffsetDateTime value) {
        return value == null ? null : value.toInstant();
    }

    private static OffsetDateTime utc(Instant instant) {
        return instant.atOffset(ZoneOffset.UTC);
    }

    /** {@code agent_run} 행 매핑. */
    private record AgentRunRow(
            UUID runId,
            UUID workspaceId,
            UUID agentId,
            UUID conversationId,
            UUID messageId,
            String idempotencyKey,
            String requestFingerprint,
            String status,
            String incompleteReason,
            String errorCode,
            String errorMessage,
            UUID reservationId,
            String output,
            OffsetDateTime createdAt,
            OffsetDateTime completedAt,
            OffsetDateTime updatedAt,
            long version) {

        static AgentRunRow from(ResultSet rs) throws SQLException {
            return new AgentRunRow(
                    rs.getObject("run_id", UUID.class),
                    rs.getObject("workspace_id", UUID.class),
                    rs.getObject("agent_id", UUID.class),
                    rs.getObject("conversation_id", UUID.class),
                    rs.getObject("message_id", UUID.class),
                    rs.getString("idempotency_key"),
                    rs.getString("request_fingerprint"),
                    rs.getString("status"),
                    rs.getString("incomplete_reason"),
                    rs.getString("error_code"),
                    rs.getString("error_message"),
                    rs.getObject("reservation_id", UUID.class),
                    rs.getString("output"),
                    rs.getObject("created_at", OffsetDateTime.class),
                    rs.getObject("completed_at", OffsetDateTime.class),
                    rs.getObject("updated_at", OffsetDateTime.class),
                    rs.getLong("version"));
        }

        AgentRun toDomain(List<AgentStep> steps) {
            return AgentRun.restore(
                    new AgentRunId(runId),
                    new WorkspaceId(workspaceId),
                    new AgentId(agentId),
                    new ConversationId(conversationId),
                    new MessageId(messageId),
                    new IdempotencyKey(idempotencyKey),
                    requestFingerprint,
                    AgentRunStatus.valueOf(status),
                    incompleteReason == null ? null : AgentRunIncompleteReason.valueOf(incompleteReason),
                    error(errorCode, errorMessage),
                    reservationId == null ? null : new ReservationId(reservationId),
                    output,
                    steps,
                    createdAt.toInstant(),
                    instant(completedAt),
                    updatedAt.toInstant(),
                    version);
        }
    }
}
