package aiops.target.orchestrator.run.infrastructure;

import aiops.target.orchestrator.fixture.InMemoryTransactions;
import aiops.target.orchestrator.run.domain.AgentRun;
import aiops.target.orchestrator.run.domain.AgentRunId;
import aiops.target.orchestrator.run.domain.AgentRunRepository;
import aiops.target.orchestrator.run.domain.AgentRunStatus;
import aiops.target.orchestrator.run.domain.AgentStep;
import aiops.target.orchestrator.run.domain.AgentStepStatus;
import aiops.target.shared.kernel.IdempotencyKey;
import java.time.Instant;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.UUID;

/**
 * 테스트 대역 Run 저장소 (메모리). 저장·조회 시 복사본 사용 → 호출 측 객체 변경과 저장 상태 분리 (DB 행 대응). 조건부 갱신 규칙은 JDBC
 * 구현과 동일 (status·version 비교).
 */
public final class InMemoryAgentRunRepository implements AgentRunRepository, InMemoryTransactions.Participant {

    /** 상태 이력 행. entityId = run_id 또는 step_id. from = null이면 생성. */
    public record History(UUID entityId, String from, String to, String reason) {}

    private Map<AgentRunId, AgentRun> runs = new LinkedHashMap<>();
    private Map<UUID, AgentStep> steps = new LinkedHashMap<>();
    private List<History> runHistory = new ArrayList<>();
    private List<History> stepHistory = new ArrayList<>();

    @Override
    public synchronized Optional<AgentRun> findById(AgentRunId id) {
        return Optional.ofNullable(runs.get(id)).map(this::withSteps);
    }

    @Override
    public synchronized Optional<AgentRun> findByIdempotencyKey(IdempotencyKey idempotencyKey) {
        return runs.values().stream()
                .filter(run -> run.idempotencyKey().equals(idempotencyKey))
                .findFirst()
                .map(this::withSteps);
    }

    @Override
    public synchronized List<AgentRunId> listOutcomeUnknownRunIds(Instant updatedBefore, int limit) {
        return runs.values().stream()
                .filter(run -> run.status() == AgentRunStatus.OUTCOME_UNKNOWN)
                .filter(run -> !run.updatedAt().isAfter(updatedBefore))
                .sorted(Comparator.comparing(AgentRun::updatedAt))
                .limit(limit)
                .map(AgentRun::id)
                .toList();
    }

    @Override
    public synchronized long countOutcomeUnknownRuns() {
        return runs.values().stream()
                .filter(run -> run.status() == AgentRunStatus.OUTCOME_UNKNOWN)
                .count();
    }

    @Override
    public synchronized boolean add(AgentRun run, String reason) {
        if (findByIdempotencyKey(run.idempotencyKey()).isPresent()) {
            return false;
        }
        runs.put(run.id(), copy(run, List.of()));
        runHistory.add(new History(run.id().value(), null, run.status().name(), reason));
        return true;
    }

    @Override
    public synchronized boolean update(AgentRun run, AgentRunStatus expectedStatus, String reason) {
        AgentRun stored = runs.get(run.id());
        if (stored == null || stored.status() != expectedStatus || stored.version() != run.version() - 1) {
            return false;
        }
        runs.put(run.id(), copy(run, List.of()));
        if (expectedStatus != run.status()) {
            runHistory.add(new History(
                    run.id().value(), expectedStatus.name(), run.status().name(), reason));
        }
        return true;
    }

    @Override
    public synchronized void addStep(AgentStep step, String reason) {
        if (steps.containsKey(step.id().value())) {
            throw new IllegalStateException("duplicate step " + step.id());
        }
        steps.put(step.id().value(), copy(step));
        stepHistory.add(new History(step.id().value(), null, step.status().name(), reason));
    }

    @Override
    public synchronized boolean updateStep(AgentStep step, AgentStepStatus expectedStatus, String reason) {
        AgentStep stored = steps.get(step.id().value());
        if (stored == null || stored.status() != expectedStatus) {
            return false;
        }
        steps.put(step.id().value(), copy(step));
        stepHistory.add(new History(
                step.id().value(), expectedStatus.name(), step.status().name(), reason));
        return true;
    }

    /** Run 상태 이력 (기록 순서). */
    public synchronized List<History> runHistory(AgentRunId id) {
        return runHistory.stream().filter(h -> h.entityId().equals(id.value())).toList();
    }

    /** 전체 스텝 상태 이력 (기록 순서). */
    public synchronized List<History> stepHistory() {
        return List.copyOf(stepHistory);
    }

    public synchronized int runCount() {
        return runs.size();
    }

    @Override
    public synchronized Object snapshot() {
        return new State(
                new LinkedHashMap<>(runs),
                new LinkedHashMap<>(steps),
                new ArrayList<>(runHistory),
                new ArrayList<>(stepHistory));
    }

    @Override
    public synchronized void restore(Object snapshot) {
        State state = (State) snapshot;
        runs = new LinkedHashMap<>(state.runs());
        steps = new LinkedHashMap<>(state.steps());
        runHistory = new ArrayList<>(state.runHistory());
        stepHistory = new ArrayList<>(state.stepHistory());
    }

    private AgentRun withSteps(AgentRun run) {
        List<AgentStep> runSteps = steps.values().stream()
                .filter(step -> step.runId().equals(run.id()))
                .sorted(Comparator.comparingInt(AgentStep::sequence))
                .toList();
        return copy(run, runSteps);
    }

    private static AgentRun copy(AgentRun run, List<AgentStep> runSteps) {
        return AgentRun.restore(
                run.id(),
                run.workspaceId(),
                run.agentId(),
                run.conversationId(),
                run.messageId(),
                run.idempotencyKey(),
                run.requestFingerprint(),
                run.status(),
                run.incompleteReason().orElse(null),
                run.error().orElse(null),
                run.reservationId().orElse(null),
                run.output().orElse(null),
                runSteps.stream().map(InMemoryAgentRunRepository::copy).toList(),
                run.createdAt(),
                run.completedAt().orElse(null),
                run.updatedAt(),
                run.version());
    }

    private static AgentStep copy(AgentStep step) {
        return AgentStep.restore(
                step.id(),
                step.runId(),
                step.sequence(),
                step.kind(),
                step.status(),
                step.model().orElse(null),
                step.toolName().orElse(null),
                step.toolCallId().orElse(null),
                step.invocationId().orElse(null),
                step.usage(),
                step.error().orElse(null),
                step.startedAt(),
                step.completedAt().orElse(null));
    }

    private record State(
            Map<AgentRunId, AgentRun> runs,
            Map<UUID, AgentStep> steps,
            List<History> runHistory,
            List<History> stepHistory) {}
}
