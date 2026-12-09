package aiops.target.orchestrator.run.infrastructure;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import aiops.target.orchestrator.OrchestratorDatabaseTest;
import aiops.target.orchestrator.TestRuns;
import aiops.target.orchestrator.run.domain.AgentRun;
import aiops.target.orchestrator.run.domain.AgentRunId;
import aiops.target.orchestrator.run.domain.AgentRunIncompleteReason;
import aiops.target.orchestrator.run.domain.AgentRunStatus;
import aiops.target.orchestrator.run.domain.AgentStep;
import aiops.target.orchestrator.run.domain.AgentStepId;
import aiops.target.orchestrator.run.domain.AgentStepStatus;
import aiops.target.orchestrator.run.domain.ErrorDetail;
import aiops.target.orchestrator.run.domain.ReservationId;
import aiops.target.orchestrator.run.domain.TokenUsage;
import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.dao.DataIntegrityViolationException;
import org.springframework.jdbc.core.simple.JdbcClient;

@OrchestratorDatabaseTest
class JdbcAgentRunRepositoryTests {

    @Autowired
    JdbcAgentRunRepository runs;

    @Autowired
    JdbcClient jdbcClient;

    TestRuns testRuns;

    @BeforeEach
    void setUp() {
        testRuns = new TestRuns(jdbcClient);
    }

    @AfterEach
    void cleanUp() {
        testRuns.deleteAll();
    }

    private static Instant now() {
        return Instant.now().truncatedTo(ChronoUnit.MICROS);
    }

    private List<Map<String, Object>> runHistory(AgentRunId id) {
        return jdbcClient
                .sql(
                        "SELECT from_status, to_status, reason FROM agent_run_status_history WHERE run_id = :id ORDER BY id")
                .param("id", id.value())
                .query()
                .listOfRows();
    }

    @Test
    void addStoresQueuedRunOncePerIdempotencyKey() {
        AgentRun run = testRuns.queued();

        assertThat(runs.add(run, "createAgentRun")).isTrue();
        AgentRun duplicate = AgentRun.queue(AgentRunId.newId(), testRuns.request("hi"), run.idempotencyKey(), now());

        assertThat(runs.add(duplicate, "createAgentRun")).isFalse();
        AgentRun found = runs.findByIdempotencyKey(run.idempotencyKey()).orElseThrow();
        assertThat(found.id()).isEqualTo(run.id());
        assertThat(found.status()).isEqualTo(AgentRunStatus.QUEUED);
        assertThat(found.requestFingerprint()).isEqualTo(run.requestFingerprint());
        assertThat(found.createdAt()).isEqualTo(run.createdAt());
        assertThat(runs.findById(duplicate.id())).isEmpty();
        assertThat(runHistory(run.id())).singleElement().satisfies(row -> {
            assertThat(row.get("from_status")).isNull();
            assertThat(row.get("to_status")).isEqualTo("QUEUED");
            assertThat(row.get("reason")).isEqualTo("createAgentRun");
        });
    }

    @Test
    void runAndStepsRoundTripThroughTransitions() {
        AgentRun run = testRuns.queued();
        runs.add(run, "createAgentRun");
        ReservationId reservationId = new ReservationId(UUID.randomUUID());
        run.reserveQuota(reservationId, now());
        assertThat(runs.update(run, AgentRunStatus.QUEUED, "reserveQuota")).isTrue();
        run.start(now());
        assertThat(runs.update(run, AgentRunStatus.QUOTA_RESERVED, "invokeModel"))
                .isTrue();
        AgentStep model = run.startModelCall(AgentStepId.newId(), now());
        assertThat(runs.update(run, AgentRunStatus.IN_PROGRESS, "invokeModel")).isTrue();
        runs.addStep(model, "invokeModel");
        UUID invocationId = UUID.randomUUID();
        model.completeModelCall(invocationId, "qwen2.5:1.5b", new TokenUsage(120, 15), now());
        assertThat(runs.updateStep(model, AgentStepStatus.IN_PROGRESS, "invokeModel"))
                .isTrue();
        AgentStep tool = run.startToolCall(AgentStepId.newId(), "calculator", "call_1", now());
        assertThat(runs.update(run, AgentRunStatus.IN_PROGRESS, "executeTool")).isTrue();
        runs.addStep(tool, "executeTool");
        tool.timeOut(new ErrorDetail("UPSTREAM_TIMEOUT", "upstream request timed out"), now());
        assertThat(runs.updateStep(tool, AgentStepStatus.IN_PROGRESS, "UPSTREAM_TIMEOUT"))
                .isTrue();
        run.markIncomplete(AgentRunIncompleteReason.MAX_STEPS_EXCEEDED, now());
        assertThat(runs.update(run, AgentRunStatus.IN_PROGRESS, "MAX_STEPS_EXCEEDED"))
                .isTrue();

        AgentRun found = runs.findById(run.id()).orElseThrow();

        assertThat(found.status()).isEqualTo(AgentRunStatus.INCOMPLETE);
        assertThat(found.incompleteReason()).contains(AgentRunIncompleteReason.MAX_STEPS_EXCEEDED);
        assertThat(found.reservationId()).contains(reservationId);
        assertThat(found.completedAt()).isEqualTo(run.completedAt());
        assertThat(found.version()).isEqualTo(run.version());
        assertThat(found.usage()).isEqualTo(new TokenUsage(120, 15));
        assertThat(found.steps()).hasSize(2);
        AgentStep foundModel = found.steps().get(0);
        assertThat(foundModel.invocationId()).contains(invocationId);
        assertThat(foundModel.model()).contains("qwen2.5:1.5b");
        AgentStep foundTool = found.steps().get(1);
        assertThat(foundTool.status()).isEqualTo(AgentStepStatus.TIMED_OUT);
        assertThat(foundTool.toolCallId()).contains("call_1");
        assertThat(foundTool.error())
                .hasValueSatisfying(e -> assertThat(e.code()).isEqualTo("UPSTREAM_TIMEOUT"));
        assertThat(runHistory(run.id()))
                .extracting(row -> row.get("to_status"))
                .containsExactly("QUEUED", "QUOTA_RESERVED", "IN_PROGRESS", "INCOMPLETE");
        assertThat(jdbcClient
                        .sql("SELECT count(*) FROM agent_step_status_history WHERE step_id IN (:model, :tool)")
                        .param("model", model.id().value())
                        .param("tool", tool.id().value())
                        .query(Long.class)
                        .single())
                .isEqualTo(4);
    }

    @Test
    void outputLimitReachedRunStoresReasonAndTruncatedOutput() {
        AgentRun run = testRuns.queued();
        runs.add(run, "createAgentRun");
        run.reserveQuota(new ReservationId(UUID.randomUUID()), now());
        assertThat(runs.update(run, AgentRunStatus.QUEUED, "reserveQuota")).isTrue();
        run.start(now());
        assertThat(runs.update(run, AgentRunStatus.QUOTA_RESERVED, "invokeModel"))
                .isTrue();
        run.reachOutputLimit("partial", now());
        assertThat(runs.update(run, AgentRunStatus.IN_PROGRESS, "OUTPUT_LIMIT_REACHED"))
                .isTrue();

        AgentRun found = runs.findById(run.id()).orElseThrow();

        assertThat(found.status()).isEqualTo(AgentRunStatus.INCOMPLETE);
        assertThat(found.incompleteReason()).contains(AgentRunIncompleteReason.OUTPUT_LIMIT_REACHED);
        assertThat(found.output()).contains("partial");
    }

    @Test
    void stepLimitFinalizationStoresPartialOutputAndExtraModelCallStep() {
        AgentRun run = testRuns.queued();
        runs.add(run, "createAgentRun");
        run.reserveQuota(new ReservationId(UUID.randomUUID()), now());
        assertThat(runs.update(run, AgentRunStatus.QUEUED, "reserveQuota")).isTrue();
        run.start(now());
        assertThat(runs.update(run, AgentRunStatus.QUOTA_RESERVED, "invokeModel"))
                .isTrue();
        AgentStep finalization = run.startModelCall(AgentStepId.newId(), now());
        assertThat(runs.update(run, AgentRunStatus.IN_PROGRESS, "invokeModel")).isTrue();
        runs.addStep(finalization, "invokeModel");
        finalization.completeModelCall(UUID.randomUUID(), "gpt", new TokenUsage(30, 5), now());
        assertThat(runs.updateStep(finalization, AgentStepStatus.IN_PROGRESS, "invokeModel"))
                .isTrue();
        run.reachStepLimit("partial answer", now());
        assertThat(runs.update(run, AgentRunStatus.IN_PROGRESS, "MAX_STEPS_EXCEEDED"))
                .isTrue();

        AgentRun found = runs.findById(run.id()).orElseThrow();

        assertThat(found.status()).isEqualTo(AgentRunStatus.INCOMPLETE);
        assertThat(found.incompleteReason()).contains(AgentRunIncompleteReason.MAX_STEPS_EXCEEDED);
        assertThat(found.output()).contains("partial answer");
        assertThat(found.usage()).isEqualTo(new TokenUsage(30, 5));
    }

    @Test
    void staleTransitionIsRejectedWithoutWrite() {
        AgentRun run = testRuns.queued();
        runs.add(run, "createAgentRun");
        AgentRun cancelling = runs.findById(run.id()).orElseThrow();
        cancelling.cancel(now());
        assertThat(runs.update(cancelling, AgentRunStatus.QUEUED, "cancelAgentRun"))
                .isTrue();

        run.reserveQuota(new ReservationId(UUID.randomUUID()), now());

        assertThat(runs.update(run, AgentRunStatus.QUEUED, "reserveQuota")).isFalse();
        AgentRun found = runs.findById(run.id()).orElseThrow();
        assertThat(found.status()).isEqualTo(AgentRunStatus.CANCELLED);
        assertThat(found.reservationId()).isEmpty();
        assertThat(runHistory(run.id())).hasSize(2);
    }

    @Test
    void stepUpdateIsConditionalOnStepStatus() {
        AgentRun run = testRuns.queued();
        runs.add(run, "createAgentRun");
        run.reserveQuota(new ReservationId(UUID.randomUUID()), now());
        runs.update(run, AgentRunStatus.QUEUED, "reserveQuota");
        run.start(now());
        runs.update(run, AgentRunStatus.QUOTA_RESERVED, "invokeModel");
        AgentStep step = run.startModelCall(AgentStepId.newId(), now());
        runs.update(run, AgentRunStatus.IN_PROGRESS, "invokeModel");
        runs.addStep(step, "invokeModel");
        step.fail(new ErrorDetail("UPSTREAM_UNAVAILABLE", "upstream responded with status 502"), now());

        assertThat(runs.updateStep(step, AgentStepStatus.IN_PROGRESS, "UPSTREAM_UNAVAILABLE"))
                .isTrue();
        assertThat(runs.updateStep(step, AgentStepStatus.IN_PROGRESS, "UPSTREAM_UNAVAILABLE"))
                .isFalse();
    }

    @Test
    void checkConstraintsRejectInconsistentRows() {
        AgentRun run = testRuns.queued();
        runs.add(run, "createAgentRun");

        assertThatThrownBy(() -> jdbcClient
                        .sql("UPDATE agent_run SET status = 'COMPLETED' WHERE run_id = :id")
                        .param("id", run.id().value())
                        .update())
                .isInstanceOf(DataIntegrityViolationException.class);
        assertThatThrownBy(() -> jdbcClient
                        .sql("UPDATE agent_run SET status = 'RUNNING' WHERE run_id = :id")
                        .param("id", run.id().value())
                        .update())
                .isInstanceOf(DataIntegrityViolationException.class);
    }

    /** 다른 테스트 행과 겹치지 않는 과거 시각에 OUTCOME_UNKNOWN 진입한 Run 저장. */
    private AgentRun storedOutcomeUnknown(Instant enteredAt) {
        AgentRun run = testRuns.queued();
        runs.add(run, "createAgentRun");
        run.reserveQuota(new ReservationId(UUID.randomUUID()), enteredAt);
        assertThat(runs.update(run, AgentRunStatus.QUEUED, "reserveQuota")).isTrue();
        run.start(enteredAt);
        assertThat(runs.update(run, AgentRunStatus.QUOTA_RESERVED, "start")).isTrue();
        run.markOutcomeUnknown(new ErrorDetail(ErrorDetail.UPSTREAM_TIMEOUT, "upstream request timed out"), enteredAt);
        assertThat(runs.update(run, AgentRunStatus.IN_PROGRESS, ErrorDetail.UPSTREAM_TIMEOUT))
                .isTrue();
        return run;
    }

    @Test
    void listOutcomeUnknownRunIdsReturnsRunsUpdatedUntilCutoffOldestFirst() {
        Instant base = Instant.parse("2000-01-01T00:00:00Z");
        AgentRun oldest = storedOutcomeUnknown(base);
        AgentRun atCutoff = storedOutcomeUnknown(base.plusSeconds(1));
        storedOutcomeUnknown(base.plusSeconds(2));
        AgentRun inProgress = testRuns.queued();
        runs.add(inProgress, "createAgentRun");
        inProgress.reserveQuota(new ReservationId(UUID.randomUUID()), base);
        runs.update(inProgress, AgentRunStatus.QUEUED, "reserveQuota");
        inProgress.start(base);
        runs.update(inProgress, AgentRunStatus.QUOTA_RESERVED, "start");

        assertThat(runs.listOutcomeUnknownRunIds(base.plusSeconds(1), 10)).containsExactly(oldest.id(), atCutoff.id());
        assertThat(runs.listOutcomeUnknownRunIds(base.plusSeconds(1), 1)).containsExactly(oldest.id());
        assertThat(runs.listOutcomeUnknownRunIds(base.minusNanos(1000), 10)).isEmpty();
    }

    /** 공유 DB 기존 행 영향 배제: 저장 전후 개수 차이로 확인. */
    @Test
    void countOutcomeUnknownRunsCountsOnlyOutcomeUnknownRows() {
        long before = runs.countOutcomeUnknownRuns();
        Instant base = Instant.parse("2000-01-01T00:00:00Z");
        storedOutcomeUnknown(base);
        storedOutcomeUnknown(base.plusSeconds(1));
        runs.add(testRuns.queued(), "createAgentRun");

        assertThat(runs.countOutcomeUnknownRuns()).isEqualTo(before + 2);
    }
}
