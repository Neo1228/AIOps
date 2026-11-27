package aiops.target.orchestrator;

import aiops.target.orchestrator.agent.domain.AgentId;
import aiops.target.orchestrator.run.domain.AgentRun;
import aiops.target.orchestrator.run.domain.AgentRunId;
import aiops.target.orchestrator.run.domain.AgentRunRequest;
import aiops.target.orchestrator.run.domain.ConversationId;
import aiops.target.orchestrator.run.domain.IdempotencyKey;
import aiops.target.orchestrator.run.domain.InputMessage;
import aiops.target.orchestrator.run.domain.MessageId;
import aiops.target.orchestrator.run.domain.MessageRole;
import aiops.target.orchestrator.run.domain.WorkspaceId;
import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.List;
import java.util.UUID;
import org.springframework.jdbc.core.simple.JdbcClient;

/** 테스트 전용 Run 생성 값과 정리. 실험 데이터와 같은 DB 공유 → 테스트가 만든 워크스페이스의 행만 삭제. */
public final class TestRuns {

    /** V2 시드 에이전트 (assistant-basic). */
    public static final AgentId SEED_AGENT = new AgentId(UUID.fromString("00000000-0000-4000-8000-000000000101"));

    private final JdbcClient jdbcClient;
    private final WorkspaceId workspaceId = new WorkspaceId(UUID.randomUUID());

    public TestRuns(JdbcClient jdbcClient) {
        this.jdbcClient = jdbcClient;
    }

    public WorkspaceId workspaceId() {
        return workspaceId;
    }

    public AgentRunRequest request(String content) {
        return new AgentRunRequest(
                workspaceId,
                SEED_AGENT,
                new ConversationId(UUID.randomUUID()),
                new MessageId(UUID.randomUUID()),
                List.of(new InputMessage(MessageRole.USER, content)));
    }

    public AgentRun queued() {
        return AgentRun.queue(
                AgentRunId.newId(),
                request("hi"),
                new IdempotencyKey("it-" + UUID.randomUUID()),
                Instant.now().truncatedTo(ChronoUnit.MICROS));
    }

    /** 이 워크스페이스의 이력·스텝·Run 행 삭제. */
    public void deleteAll() {
        String runs = "SELECT run_id FROM agent_run WHERE workspace_id = :workspaceId";
        jdbcClient
                .sql(
                        "DELETE FROM agent_step_status_history WHERE step_id IN (SELECT step_id FROM agent_step WHERE run_id IN ("
                                + runs + "))")
                .param("workspaceId", workspaceId.value())
                .update();
        jdbcClient
                .sql("DELETE FROM agent_step WHERE run_id IN (" + runs + ")")
                .param("workspaceId", workspaceId.value())
                .update();
        jdbcClient
                .sql("DELETE FROM agent_run_status_history WHERE run_id IN (" + runs + ")")
                .param("workspaceId", workspaceId.value())
                .update();
        jdbcClient
                .sql("DELETE FROM agent_run WHERE workspace_id = :workspaceId")
                .param("workspaceId", workspaceId.value())
                .update();
    }
}
