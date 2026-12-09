package aiops.target.orchestrator.run.application;

import aiops.target.orchestrator.agent.domain.AgentDefinition;
import aiops.target.orchestrator.agent.domain.AgentDefinitionRepository;
import aiops.target.orchestrator.agent.domain.AgentNotFoundException;
import aiops.target.orchestrator.run.application.tool.ToolExecutionCallback;
import aiops.target.orchestrator.run.application.tool.ToolPolicyChain;
import aiops.target.orchestrator.run.application.tool.ToolUseHeuristics;
import aiops.target.orchestrator.run.domain.AgentRun;
import aiops.target.orchestrator.run.domain.AgentRunId;
import aiops.target.orchestrator.run.domain.AgentRunIncompleteReason;
import aiops.target.orchestrator.run.domain.AgentRunRepository;
import aiops.target.orchestrator.run.domain.AgentRunStatus;
import aiops.target.orchestrator.run.domain.AgentStep;
import aiops.target.orchestrator.run.domain.AgentStepId;
import aiops.target.orchestrator.run.domain.AgentStepStatus;
import aiops.target.orchestrator.run.domain.Downstream;
import aiops.target.orchestrator.run.domain.DownstreamFailedException;
import aiops.target.orchestrator.run.domain.DownstreamFailure;
import aiops.target.orchestrator.run.domain.DownstreamRejectedException;
import aiops.target.orchestrator.run.domain.ErrorDetail;
import aiops.target.orchestrator.run.domain.InputMessage;
import aiops.target.orchestrator.run.domain.ModelClient;
import aiops.target.orchestrator.run.domain.ModelCompletion;
import aiops.target.orchestrator.run.domain.ModelMessage;
import aiops.target.orchestrator.run.domain.ModelMessageRole;
import aiops.target.orchestrator.run.domain.ModelPrompt;
import aiops.target.orchestrator.run.domain.ModelTool;
import aiops.target.orchestrator.run.domain.PropagationContext;
import aiops.target.orchestrator.run.domain.QuotaClient;
import aiops.target.orchestrator.run.domain.ReservationId;
import aiops.target.orchestrator.run.domain.ToolBatchResult;
import aiops.target.orchestrator.run.domain.ToolBatchStatus;
import aiops.target.orchestrator.run.domain.ToolCall;
import aiops.target.orchestrator.run.domain.ToolClient;
import aiops.target.orchestrator.run.domain.ToolInvocation;
import aiops.target.orchestrator.run.domain.ToolResult;
import aiops.target.shared.kernel.IdempotencyKey;
import aiops.target.shared.web.IdempotencyKeyReusedException;
import aiops.target.shared.web.IdempotencyRequestInProgressException;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Objects;
import java.util.Optional;
import java.util.Set;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.transaction.support.TransactionOperations;

/**
 * Agent Run 오케스트레이션 사가: 쿼터 예약 → {모델 호출 → 툴 실행} 반복 → 확정(capture) 또는 보상(해제). 근거:
 * docs/architecture/target-system.md §3·§5, ADR-0008.
 *
 * <ul>
 *   <li>트랜잭션 범위: 상태 전이 저장까지. 원격 호출은 트랜잭션 밖
 *   <li>종료 전이 저장 후 확정·해제 호출. 호출 실패는 로그만 기록, 예약은 usage-service 만료 처리에 위임
 *   <li>조건부 갱신 충돌 = 동시 취소: 재조회 결과 반환, 저장 전 획득한 예약은 해제
 *   <li>모델 호출 timeout·응답 유실: OUTCOME_UNKNOWN, 쿼터 예약 유지(대사 대상), 재시도 없음
 *   <li>스텝 한도 도달 + 툴 결과 존재: 툴 없는 모델 호출 1회(한도 초과분 스텝)로 최종 응답 생성, INCOMPLETE(MAX_STEPS_EXCEEDED) + 응답 기록. 호출 실패 시 출력 없이 INCOMPLETE
 *   <li>최종 응답 finish_reason LENGTH: INCOMPLETE(OUTPUT_LIMIT_REACHED), 잘린 응답 기록 + 실제 사용량 확정
 *   <li>Run 마감: 생성 시각 + run timeout. 하위 호출 상한 = 각 read timeout과 남은 시간 중 작은 값
 * </ul>
 */
public class AgentRunSaga {

    private static final Logger log = LoggerFactory.getLogger(AgentRunSaga.class);

    static final String CREATE_AGENT_RUN = "createAgentRun";
    static final String RESERVE_QUOTA = "reserveQuota";
    static final String INVOKE_MODEL = "invokeModel";
    static final String EXECUTE_TOOL = "executeTool";

    /** 그대로 전달하는 하위 정책 거절 코드 (Run REJECTED). 그 밖의 거절은 하위 계약 위반으로 보고 FAILED. */
    private static final Set<String> PROPAGATED_REJECTIONS =
            Set.of(ErrorDetail.QUOTA_EXCEEDED, ErrorDetail.WORKSPACE_NOT_FOUND);

    /** 스텝 한도 도달 시 최종 응답 호출에 덧붙이는 지시. */
    static final String STEP_LIMIT_INSTRUCTION =
            "The step limit for this request is reached and no more tools are available. "
                    + "Answer now using only the tool results already collected. "
                    + "State which requested parts could not be fetched because of the step limit. "
                    + "Do not request any tool.";

    /** 한도로 실행하지 못한 툴 호출에 전달하는 결과. */
    static final String STEP_LIMIT_TOOL_RESULT =
            "tool error STEP_LIMIT_REACHED: not executed because the step limit was reached";

    private static final Set<AgentRunStatus> RUNNING =
            Set.of(AgentRunStatus.QUEUED, AgentRunStatus.QUOTA_RESERVED, AgentRunStatus.IN_PROGRESS);

    private final AgentDefinitionRepository agents;
    private final AgentRunRepository runs;
    private final QuotaClient quota;
    private final ModelClient models;
    private final ToolClient tools;
    private final ToolCatalog toolCatalog;
    private final TransactionOperations transactions;
    private final Clock clock;
    private final Duration runTimeout;
    private final ToolExecutionCallback toolExecutionCallback;

    public AgentRunSaga(
            AgentDefinitionRepository agents,
            AgentRunRepository runs,
            QuotaClient quota,
            ModelClient models,
            ToolClient tools,
            TransactionOperations transactions,
            Clock clock,
            Duration runTimeout) {
        this(agents, runs, quota, models, tools, transactions, clock, runTimeout, ToolExecutionCallback.noop());
    }

    public AgentRunSaga(
            AgentDefinitionRepository agents,
            AgentRunRepository runs,
            QuotaClient quota,
            ModelClient models,
            ToolClient tools,
            TransactionOperations transactions,
            Clock clock,
            Duration runTimeout,
            ToolExecutionCallback toolExecutionCallback) {
        this.agents = Objects.requireNonNull(agents, "agents must not be null");
        this.runs = Objects.requireNonNull(runs, "runs must not be null");
        this.quota = Objects.requireNonNull(quota, "quota must not be null");
        this.models = Objects.requireNonNull(models, "models must not be null");
        this.tools = Objects.requireNonNull(tools, "tools must not be null");
        this.toolCatalog = new ToolCatalog(tools);
        this.transactions = Objects.requireNonNull(transactions, "transactions must not be null");
        this.clock = Objects.requireNonNull(clock, "clock must not be null");
        this.runTimeout = Objects.requireNonNull(runTimeout, "runTimeout must not be null");
        this.toolExecutionCallback =
                Objects.requireNonNull(toolExecutionCallback, "toolExecutionCallback must not be null");
    }

    /** 적용 중인 Run 전체 제한 시간. */
    public Duration runTimeout() {
        return runTimeout;
    }

    /**
     * Run 생성·동기 실행. 종료 상태 또는 OUTCOME_UNKNOWN 도달 시 반환.
     *
     * <p>같은 멱등 키·같은 본문 재요청: 기존 Run 반환(재실행 없음).
     *
     * @throws AgentNotFoundException 미등록 에이전트 (Run 미생성)
     * @throws IdempotencyKeyReusedException 같은 멱등 키, 다른 본문
     * @throws IdempotencyRequestInProgressException 같은 멱등 키의 Run 실행 중
     */
    public AgentRun createAgentRun(CreateAgentRunCommand command) {
        Objects.requireNonNull(command, "command must not be null");
        String fingerprint = command.request().fingerprint();
        Optional<AgentRun> existing = runs.findByIdempotencyKey(command.idempotencyKey());
        if (existing.isPresent()) {
            return replay(existing.get(), fingerprint, command.idempotencyKey());
        }
        AgentDefinition agent = agents.findById(command.request().agentId())
                .orElseThrow(() -> new AgentNotFoundException(command.request().agentId()));
        AgentRun run = AgentRun.queue(AgentRunId.newId(), command.request(), command.idempotencyKey(), now());
        if (!Boolean.TRUE.equals(transactions.execute(status -> runs.add(run, CREATE_AGENT_RUN)))) {
            AgentRun winner = runs.findByIdempotencyKey(command.idempotencyKey())
                    .orElseThrow(() -> new IllegalStateException(
                            "idempotency key conflict without stored run: " + command.idempotencyKey()));
            return replay(winner, fingerprint, command.idempotencyKey());
        }
        EventLog.info(
                log,
                "agent_run_created",
                "run_id",
                run.id(),
                "workspace_id",
                run.workspaceId(),
                "conversation_id",
                run.conversationId(),
                "gen_ai.agent.name",
                agent.name(),
                "input_messages",
                command.request().inputMessages().size());
        return new Execution(run, agent, command).execute();
    }

    private static AgentRun replay(AgentRun existing, String fingerprint, IdempotencyKey key) {
        if (!existing.requestFingerprint().equals(fingerprint)) {
            throw new IdempotencyKeyReusedException(key);
        }
        if (RUNNING.contains(existing.status())) {
            throw new IdempotencyRequestInProgressException(key);
        }
        return existing;
    }

    private Instant now() {
        return clock.instant().truncatedTo(ChronoUnit.MICROS);
    }

    /** 종료·결과 불명 전이 저장 후의 쿼터 처리: 확정, 해제(보상), 유지. */
    private enum QuotaAction {
        CAPTURE,
        RELEASE,
        KEEP
    }

    /** Run 하나의 실행 상태: 메시지 누적, 모델 제공 툴, 마감 시각. 단일 스레드 전용. */
    private final class Execution {

        private final AgentRun run;
        private final AgentDefinition agent;
        private final PropagationContext context;
        private final Instant deadline;

        private final List<ModelMessage> messages = new ArrayList<>();
        private final Map<String, String> toolOutputs = new HashMap<>();
        private final Set<String> executedTools = new HashSet<>();
        private final ToolPolicyChain toolPolicies = ToolPolicyChain.defaults();
        private final String userInput;
        private static final int MAX_TOOL_REMINDERS = 1;
        private int toolReminders;
        private List<ModelTool> modelTools = List.of();

        Execution(AgentRun run, AgentDefinition agent, CreateAgentRunCommand command) {
            this.run = run;
            this.agent = agent;
            this.context = new PropagationContext(command.traceparent(), run.workspaceId());
            this.deadline = run.createdAt().plus(runTimeout);
            this.userInput = command.request().inputMessages().stream()
                    .map(InputMessage::content)
                    .reduce("", (left, right) -> left + " " + right);
            messages.add(ModelMessage.system(agent.systemPrompt()));
            for (InputMessage message : command.request().inputMessages()) {
                messages.add(ModelMessage.of(message));
            }
        }

        AgentRun execute() {
            try {
                Optional<AgentRun> concluded = reserveQuota();
                if (concluded.isEmpty()) {
                    concluded = startSteps();
                }
                while (concluded.isEmpty()) {
                    concluded = checkBudget().or(this::modelStep);
                }
                return concluded.get();
            } catch (RuntimeException e) {
                failOnUnexpected(e);
                throw e;
            }
        }

        /**
         * 예상 밖 예외(DB 오류 등): 저장 상태 재조회 후 실행 중이면 FAILED(INTERNAL_ERROR) + 해제 시도. 정리 실패는 원래 예외에 suppressed로
         * 첨부. 원래 예외는 호출 측 전달(500).
         */
        private void failOnUnexpected(RuntimeException cause) {
            log.error("agent run {} execution failed unexpectedly", run.id(), cause);
            try {
                AgentRun current = runs.findById(run.id()).orElseThrow();
                if (!RUNNING.contains(current.status())) {
                    return;
                }
                AgentRunStatus from = current.status();
                current.fail(new ErrorDetail(ErrorDetail.INTERNAL_ERROR, "internal error"), now());
                if (Boolean.TRUE.equals(
                        transactions.execute(status -> runs.update(current, from, ErrorDetail.INTERNAL_ERROR)))) {
                    current.reservationId().ifPresent(this::release);
                }
            } catch (RuntimeException cleanup) {
                cause.addSuppressed(cleanup);
            }
        }

        /** QUEUED → QUOTA_RESERVED | REJECTED | FAILED. */
        private Optional<AgentRun> reserveQuota() {
            ReservationId reservationId;
            try {
                reservationId = quota.reserveQuota(
                        run.workspaceId(),
                        run.id(),
                        agent.reservedTokens(),
                        "agent-run-" + run.id(),
                        context,
                        remaining());
            } catch (DownstreamRejectedException e) {
                logRejected(e);
                if (PROPAGATED_REJECTIONS.contains(e.code())) {
                    return Optional.of(conclude(AgentRun::reject, e.toErrorDetail(), QuotaAction.KEEP));
                }
                return Optional.of(conclude(AgentRun::fail, unexpectedRejection(), QuotaAction.KEEP));
            } catch (DownstreamFailedException e) {
                logFailed(e);
                return Optional.of(conclude(AgentRun::fail, e.toErrorDetail(), QuotaAction.KEEP));
            }
            AgentRunStatus from = run.status();
            run.reserveQuota(reservationId, now());
            if (!save(from, RESERVE_QUOTA)) {
                // 동시 취소: 저장되지 않은 예약은 취소 처리 대상 밖 → 사가가 해제
                release(reservationId);
                return Optional.of(reloaded());
            }
            return Optional.empty();
        }

        /** 모델 제공 툴 확보 후 QUOTA_RESERVED → IN_PROGRESS. 툴 목록 조회 실패 시 QUOTA_RESERVED → FAILED + 해제. */
        private Optional<AgentRun> startSteps() {
            try {
                modelTools = toolCatalog.modelTools(agent.allowedTools(), context, remaining());
            } catch (DownstreamRejectedException e) {
                logRejected(e);
                return Optional.of(conclude(AgentRun::fail, unexpectedRejection(), QuotaAction.RELEASE));
            } catch (DownstreamFailedException e) {
                logFailed(e);
                return Optional.of(conclude(AgentRun::fail, e.toErrorDetail(), QuotaAction.RELEASE));
            }
            AgentRunStatus from = run.status();
            run.start(now());
            return save(from, INVOKE_MODEL) ? Optional.empty() : Optional.of(reloaded());
        }

        /** 마감 경과: FAILED + 해제. 스텝 한도 도달: INCOMPLETE + 실제 사용량 확정. */
        private Optional<AgentRun> checkBudget() {
            if (!clock.instant().isBefore(deadline)) {
                ErrorDetail error = new ErrorDetail(ErrorDetail.UPSTREAM_TIMEOUT, "agent run deadline exceeded");
                return Optional.of(conclude(AgentRun::fail, error, QuotaAction.RELEASE));
            }
            if (run.stepCount() >= agent.maxSteps()) {
                return Optional.of(concludeAtStepLimit());
            }
            return Optional.empty();
        }

        /**
         * 스텝 한도 도달 종료. 툴 결과가 모인 Run은 툴 없는 모델 호출 1회로 최종 응답을 만들어 output에 기록 (max_steps 초과분 MODEL_CALL 스텝). 호출 실패·빈 응답은
         * output 없이 INCOMPLETE 유지 (FAILED 전환 없음). 근거: ADR-0068.
         */
        private AgentRun concludeAtStepLimit() {
            String partialOutput = null;
            if (hasToolResult()) {
                AgentStep step = run.startModelCall(AgentStepId.newId(), now());
                if (!saveWithStep(step, INVOKE_MODEL)) {
                    return reloaded();
                }
                partialOutput = finalizeWithoutTools(step);
            }
            AgentRunStatus from = run.status();
            run.reachStepLimit(partialOutput, now());
            return finish(from, AgentRunIncompleteReason.MAX_STEPS_EXCEEDED.name(), QuotaAction.CAPTURE);
        }

        private boolean hasToolResult() {
            return messages.stream().anyMatch(message -> message.role() == ModelMessageRole.TOOL);
        }

        /** 툴 없는 최종 모델 호출. 성공 시 비어 있지 않은 최종 응답, 그 밖(실패·툴 호출 응답·빈 응답)은 null. 스텝은 결과대로 기록. */
        private String finalizeWithoutTools(AgentStep step) {
            ModelCompletion completion;
            try {
                completion = models.invokeModel(finalAnswerPrompt(), step.id().toString(), context, remaining());
            } catch (DownstreamFailedException e) {
                logFailed(e);
                recordStepFailure(step, e.failure(), e.toErrorDetail());
                return null;
            } catch (DownstreamRejectedException e) {
                logRejected(e);
                step.fail(e.toErrorDetail(), now());
                saveStep(step, e.code());
                return null;
            }
            step.completeModelCall(completion.invocationId(), completion.model(), completion.usage(), now());
            saveStep(step, INVOKE_MODEL);
            String content = completion.content();
            if (!completion.isFinalAnswer() || content == null || content.isBlank()) {
                log.info("step limit finalization produced no answer run={}", run.id());
                return null;
            }
            return content;
        }

        /**
         * 최종 응답 요청: 툴 미제공 + 지시 메시지. 한도로 실행하지 못한 툴 호출(마지막 어시스턴트 툴 호출 메시지의 결과 없는 항목)에는 미실행 결과를 붙여 메시지 쌍을 맞춘다.
         */
        private ModelPrompt finalAnswerPrompt() {
            List<ModelMessage> finalMessages = new ArrayList<>(messages);
            Set<String> answered = new HashSet<>();
            List<ToolCall> pending = List.of();
            for (ModelMessage message : messages) {
                if (message.role() == ModelMessageRole.ASSISTANT
                        && !message.toolCalls().isEmpty()) {
                    pending = message.toolCalls();
                } else if (message.role() == ModelMessageRole.TOOL) {
                    answered.add(message.toolCallId());
                }
            }
            for (ToolCall toolCall : pending) {
                if (!answered.contains(toolCall.toolCallId())) {
                    finalMessages.add(ModelMessage.toolResult(toolCall.toolCallId(), STEP_LIMIT_TOOL_RESULT));
                }
            }
            finalMessages.add(ModelMessage.system(STEP_LIMIT_INSTRUCTION));
            return new ModelPrompt(
                    run.workspaceId(),
                    run.id(),
                    reservationId(),
                    agent.model(),
                    finalMessages,
                    List.of(),
                    agent.maxOutputTokens());
        }

        /** MODEL_CALL 스텝 하나와 이어지는 TOOL_CALL 스텝들. 계속 진행이면 빈 값. */
        private Optional<AgentRun> modelStep() {
            AgentStep step = run.startModelCall(AgentStepId.newId(), now());
            if (!saveWithStep(step, INVOKE_MODEL)) {
                return Optional.of(reloaded());
            }
            ModelCompletion completion;
            try {
                completion = models.invokeModel(prompt(), step.id().toString(), context, remaining());
            } catch (DownstreamFailedException e) {
                logFailed(e);
                ErrorDetail error = e.toErrorDetail();
                recordStepFailure(step, e.failure(), error);
                if (e.failure().isOutcomeUnknown()) {
                    return Optional.of(conclude(AgentRun::markOutcomeUnknown, error, QuotaAction.KEEP));
                }
                return Optional.of(conclude(AgentRun::fail, error, QuotaAction.RELEASE));
            } catch (DownstreamRejectedException e) {
                logRejected(e);
                step.fail(e.toErrorDetail(), now());
                saveStep(step, e.code());
                return Optional.of(conclude(AgentRun::fail, unexpectedRejection(), QuotaAction.RELEASE));
            }
            step.completeModelCall(completion.invocationId(), completion.model(), completion.usage(), now());
            saveStep(step, INVOKE_MODEL);
            if (completion.isOutputLimitReached()) {
                // 잘린 최종 응답: 성공(COMPLETED)과 구분, 실제 사용량 확정 (MAX_STEPS_EXCEEDED와 같은 보상 규칙)
                AgentRunStatus from = run.status();
                run.reachOutputLimit(Objects.requireNonNullElse(completion.content(), ""), now());
                return Optional.of(
                        finish(from, AgentRunIncompleteReason.OUTPUT_LIMIT_REACHED.name(), QuotaAction.CAPTURE));
            }
            if (completion.isFinalAnswer()) {
                String reminder = toolReminder(completion);
                if (reminder != null) {
                    toolReminders++;
                    log.info("tool reminder run={} count={} message={}", run.id(), toolReminders, reminder);
                    messages.add(ModelMessage.system(reminder));
                    return Optional.empty();
                }
                AgentRunStatus from = run.status();
                run.complete(completion.content(), now());
                return Optional.of(finish(from, INVOKE_MODEL, QuotaAction.CAPTURE));
            }
            List<ToolCall> toolCalls = completion.toolCalls();
            messages.add(ModelMessage.assistantToolCalls(toolCalls));
            if (toolCalls.size() > 1 && canBatch(toolCalls)) {
                return toolSteps(toolCalls);
            }
            for (ToolCall toolCall : toolCalls) {
                String cached = cachedToolOutput(toolCall);
                if (cached != null) {
                    log.info("tool call reused run={} tool={}", run.id(), toolCall.toolName());
                    messages.add(ModelMessage.toolResult(toolCall.toolCallId(), cached));
                    continue;
                }
                Optional<AgentRun> concluded = checkBudget().or(() -> toolStep(toolCall));
                if (concluded.isPresent()) {
                    return concluded;
                }
            }
            return Optional.empty();
        }

        /** 일괄 실행 가능 조건: API 상한 16건, 스텝 여유, Run 마감 전. 불가하면 기존 순차 경로. */
        private boolean canBatch(List<ToolCall> toolCalls) {
            return toolCalls.size() <= 16
                    && run.stepCount() + toolCalls.size() <= agent.maxSteps()
                    && clock.instant().isBefore(deadline);
        }

        /** 여러 TOOL_CALL을 스텝으로 준비한 뒤 tool-runtime 일괄 API로 병렬 실행한다. */
        private Optional<AgentRun> toolSteps(List<ToolCall> toolCalls) {
            Optional<AgentRun> budget = checkBudget();
            if (budget.isPresent()) {
                return budget;
            }
            List<PreparedCall> prepared = new ArrayList<>();
            for (ToolCall toolCall : toolCalls) {
                String cached = cachedToolOutput(toolCall);
                if (cached != null) {
                    log.info("tool call reused run={} tool={}", run.id(), toolCall.toolName());
                    prepared.add(new CachedToolCall(toolCall, cached));
                    continue;
                }
                Optional<AgentRun> aborted = prepareBatchCall(toolCall, prepared);
                if (aborted.isPresent()) {
                    return aborted;
                }
            }
            List<ExecutableToolCall> executable = prepared.stream()
                    .filter(ExecutableToolCall.class::isInstance)
                    .map(ExecutableToolCall.class::cast)
                    .toList();
            if (executable.isEmpty()) {
                appendCachedAndRejected(prepared);
                return Optional.empty();
            }
            return executeBatch(prepared, executable);
        }

        /** 스텝 시작·허용·정책까지 수행하고 실행 대기 목록에 넣는다. 거절은 스텝 FAILED로 기록. */
        private Optional<AgentRun> prepareBatchCall(ToolCall toolCall, List<PreparedCall> prepared) {
            AgentStep step = run.startToolCall(AgentStepId.newId(), toolCall.toolName(), toolCall.toolCallId(), now());
            if (!saveWithStep(step, EXECUTE_TOOL)) {
                return Optional.of(reloaded());
            }
            String stepId = step.id().toString();
            toolExecutionStarted(toolCall, stepId);
            if (!agent.allowsTool(toolCall.toolName())) {
                ErrorDetail error = new ErrorDetail(ErrorDetail.TOOL_NOT_FOUND, "tool is not allowed for this agent");
                step.fail(error, now());
                saveStep(step, error.code());
                toolExecutionFinished(toolCall, stepId, false, error.code());
                prepared.add(new RejectedToolCall(toolCall, error));
                return Optional.empty();
            }
            Optional<ErrorDetail> policyViolation = toolPolicies.check(toolCall, userInput);
            if (policyViolation.isPresent()) {
                ErrorDetail error = policyViolation.get();
                step.fail(error, now());
                saveStep(step, error.code());
                toolExecutionFinished(toolCall, stepId, false, error.code());
                log.info("tool selection rejected run={} tool={}", run.id(), toolCall.toolName());
                prepared.add(new RejectedToolCall(toolCall, error));
                return Optional.empty();
            }
            prepared.add(new ExecutableToolCall(toolCall, step));
            return Optional.empty();
        }

        private Optional<AgentRun> executeBatch(List<PreparedCall> prepared, List<ExecutableToolCall> executable) {
            List<ToolInvocation> invocations = executable.stream()
                    .map(call ->
                            new ToolInvocation(call.toolCall(), call.step().id().toString()))
                    .toList();
            List<ToolBatchResult> results;
            try {
                results = tools.executeTools(run.workspaceId(), run.id(), invocations, context, remaining());
            } catch (DownstreamFailedException e) {
                logFailed(e);
                ErrorDetail error = e.toErrorDetail();
                for (ExecutableToolCall call : executable) {
                    recordStepFailure(call.step(), e.failure(), error);
                    toolExecutionFinished(call.toolCall(), call.step().id().toString(), false, error.code());
                }
                appendCachedAndRejected(prepared);
                return Optional.of(conclude(AgentRun::fail, error, QuotaAction.RELEASE));
            }
            if (results.size() != executable.size()) {
                DownstreamFailedException e = new DownstreamFailedException(
                        Downstream.TOOL_RUNTIME, DownstreamFailure.ERROR_RESPONSE, "batch result size mismatch");
                for (ExecutableToolCall call : executable) {
                    recordStepFailure(call.step(), e.failure(), e.toErrorDetail());
                    toolExecutionFinished(
                            call.toolCall(),
                            call.step().id().toString(),
                            false,
                            e.toErrorDetail().code());
                }
                appendCachedAndRejected(prepared);
                return Optional.of(conclude(AgentRun::fail, e.toErrorDetail(), QuotaAction.RELEASE));
            }
            int executableIndex = 0;
            for (PreparedCall call : prepared) {
                if (call instanceof CachedToolCall cached) {
                    messages.add(ModelMessage.toolResult(cached.toolCall().toolCallId(), cached.output()));
                } else if (call instanceof RejectedToolCall rejected) {
                    messages.add(
                            ModelMessage.toolResult(rejected.toolCall().toolCallId(), toolError(rejected.error())));
                } else if (call instanceof ExecutableToolCall running) {
                    ToolBatchResult result = results.get(executableIndex++);
                    String stepId = running.step().id().toString();
                    if (result.status() == ToolBatchStatus.COMPLETED) {
                        ToolResult toolResult = Objects.requireNonNull(result.result(), "completed batch result");
                        toolOutputs.put(toolKey(running.toolCall()), toolResult.output());
                        executedTools.add(running.toolCall().toolName());
                        running.step().completeToolCall(toolResult.invocationId(), now());
                        saveStep(running.step(), EXECUTE_TOOL);
                        toolExecutionFinished(running.toolCall(), stepId, true, toolResult.output());
                        messages.add(ModelMessage.toolResult(running.toolCall().toolCallId(), toolResult.output()));
                    } else if (result.status() == ToolBatchStatus.REJECTED) {
                        ErrorDetail error = Objects.requireNonNull(result.error(), "rejected batch error");
                        running.step().fail(error, now());
                        saveStep(running.step(), error.code());
                        toolExecutionFinished(running.toolCall(), stepId, false, error.code());
                        messages.add(ModelMessage.toolResult(running.toolCall().toolCallId(), toolError(error)));
                    } else {
                        ErrorDetail error = Objects.requireNonNull(result.error(), "failed batch error");
                        DownstreamFailure failure = result.status() == ToolBatchStatus.TIMED_OUT
                                ? DownstreamFailure.TIMED_OUT
                                : DownstreamFailure.ERROR_RESPONSE;
                        recordStepFailure(running.step(), failure, error);
                        toolExecutionFinished(running.toolCall(), stepId, false, error.code());
                        return Optional.of(conclude(AgentRun::fail, error, QuotaAction.RELEASE));
                    }
                }
            }
            return Optional.empty();
        }

        private void appendCachedAndRejected(List<PreparedCall> prepared) {
            for (PreparedCall call : prepared) {
                if (call instanceof CachedToolCall cached) {
                    messages.add(ModelMessage.toolResult(cached.toolCall().toolCallId(), cached.output()));
                } else if (call instanceof RejectedToolCall rejected) {
                    messages.add(
                            ModelMessage.toolResult(rejected.toolCall().toolCallId(), toolError(rejected.error())));
                }
            }
        }

        private sealed interface PreparedCall permits CachedToolCall, RejectedToolCall, ExecutableToolCall {}

        private record CachedToolCall(ToolCall toolCall, String output) implements PreparedCall {}

        private record RejectedToolCall(ToolCall toolCall, ErrorDetail error) implements PreparedCall {}

        private record ExecutableToolCall(ToolCall toolCall, AgentStep step) implements PreparedCall {}

        /** TOOL_CALL 스텝 하나. 허용 목록 밖 툴·툴 실행 정책 거절(404·422 등)은 스텝 FAILED + 모델에 오류 결과 전달 후 계속. 툴 실행 시스템
         * 장애는 Run FAILED + 해제.
         */
        private Optional<AgentRun> toolStep(ToolCall toolCall) {
            AgentStep step = run.startToolCall(AgentStepId.newId(), toolCall.toolName(), toolCall.toolCallId(), now());
            if (!saveWithStep(step, EXECUTE_TOOL)) {
                return Optional.of(reloaded());
            }
            String stepId = step.id().toString();
            toolExecutionStarted(toolCall, stepId);
            if (!agent.allowsTool(toolCall.toolName())) {
                ErrorDetail error = new ErrorDetail(ErrorDetail.TOOL_NOT_FOUND, "tool is not allowed for this agent");
                step.fail(error, now());
                saveStep(step, error.code());
                toolExecutionFinished(toolCall, stepId, false, error.code());
                messages.add(ModelMessage.toolResult(toolCall.toolCallId(), toolError(error)));
                return Optional.empty();
            }
            Optional<ErrorDetail> policyViolation = toolPolicies.check(toolCall, userInput);
            if (policyViolation.isPresent()) {
                ErrorDetail error = policyViolation.get();
                step.fail(error, now());
                saveStep(step, error.code());
                toolExecutionFinished(toolCall, stepId, false, error.code());
                log.info("tool selection rejected run={} tool={}", run.id(), toolCall.toolName());
                messages.add(ModelMessage.toolResult(toolCall.toolCallId(), toolError(error)));
                return Optional.empty();
            }
            try {
                ToolResult result =
                        tools.executeTool(run.workspaceId(), run.id(), toolCall, stepId, context, remaining());
                toolOutputs.put(toolKey(toolCall), result.output());
                executedTools.add(toolCall.toolName());
                step.completeToolCall(result.invocationId(), now());
                saveStep(step, EXECUTE_TOOL);
                toolExecutionFinished(toolCall, stepId, true, result.output());
                messages.add(ModelMessage.toolResult(toolCall.toolCallId(), result.output()));
                return Optional.empty();
            } catch (DownstreamRejectedException e) {
                logRejected(e);
                step.fail(e.toErrorDetail(), now());
                saveStep(step, e.code());
                toolExecutionFinished(toolCall, stepId, false, e.code());
                messages.add(ModelMessage.toolResult(toolCall.toolCallId(), toolError(e.toErrorDetail())));
                return Optional.empty();
            } catch (DownstreamFailedException e) {
                logFailed(e);
                ErrorDetail error = e.toErrorDetail();
                recordStepFailure(step, e.failure(), error);
                toolExecutionFinished(toolCall, stepId, false, error.code());
                return Optional.of(conclude(AgentRun::fail, error, QuotaAction.RELEASE));
            }
        }

        /** 콜백 예외는 기록만 하고 무시한다. 콜백이 사가 동작을 바꾸지 않는다. */
        private void toolExecutionStarted(ToolCall toolCall, String stepId) {
            try {
                toolExecutionCallback.onStart(toolCall, stepId);
            } catch (RuntimeException e) {
                log.warn("tool execution callback failed run={} tool={} phase=start", run.id(), toolCall.toolName(), e);
            }
        }

        private void toolExecutionFinished(ToolCall toolCall, String stepId, boolean ok, String detail) {
            try {
                toolExecutionCallback.onResult(toolCall, stepId, ok, detail);
            } catch (RuntimeException e) {
                log.warn(
                        "tool execution callback failed run={} tool={} phase=result", run.id(), toolCall.toolName(), e);
            }
        }

        private String toolReminder(ModelCompletion completion) {
            if (toolReminders >= MAX_TOOL_REMINDERS || completion.content() == null) {
                return null;
            }
            List<String> reminders = new ArrayList<>();
            if (agent.allowsTool("calculator")
                    && !executedTools.contains("calculator")
                    && ToolUseHeuristics.requiresCalculator(userInput)) {
                reminders.add("You must call the calculator tool for arithmetic. Do not compute mentally.");
            }
            if (agent.allowsTool("current_time")
                    && !executedTools.contains("current_time")
                    && ToolUseHeuristics.requiresCurrentTime(userInput)) {
                reminders.add("You must call the current_time tool for the current time or date. Do not guess.");
            }
            return reminders.isEmpty() ? null : String.join(" ", reminders);
        }

        private String cachedToolOutput(ToolCall toolCall) {
            return agent.allowsTool(toolCall.toolName()) ? toolOutputs.get(toolKey(toolCall)) : null;
        }

        private static String toolKey(ToolCall toolCall) {
            StringBuilder builder = new StringBuilder(toolCall.toolName()).append('\u0000');
            appendCanonical(builder, toolCall.arguments());
            return builder.toString();
        }

        private static void appendCanonical(StringBuilder out, Object value) {
            if (value instanceof Map<?, ?> map) {
                out.append('{');
                map.entrySet().stream()
                        .sorted((left, right) ->
                                String.valueOf(left.getKey()).compareTo(String.valueOf(right.getKey())))
                        .forEach(entry -> {
                            out.append(entry.getKey()).append('=');
                            appendCanonical(out, entry.getValue());
                            out.append(',');
                        });
                out.append('}');
            } else if (value instanceof List<?> list) {
                out.append('[');
                list.forEach(item -> {
                    appendCanonical(out, item);
                    out.append(',');
                });
                out.append(']');
            } else {
                out.append(value);
            }
        }

        private ModelPrompt prompt() {
            return new ModelPrompt(
                    run.workspaceId(),
                    run.id(),
                    reservationId(),
                    agent.model(),
                    messages,
                    modelTools,
                    agent.maxOutputTokens());
        }

        private void recordStepFailure(AgentStep step, DownstreamFailure failure, ErrorDetail error) {
            if (failure == DownstreamFailure.TIMED_OUT) {
                step.timeOut(error, now());
            } else {
                step.fail(error, now());
            }
            saveStep(step, error.code());
        }

        /** 오류 기록 전이(FAILED·REJECTED·OUTCOME_UNKNOWN) 저장과 쿼터 처리. */
        private AgentRun conclude(
                TriConsumer<AgentRun, ErrorDetail, Instant> transition, ErrorDetail error, QuotaAction quotaAction) {
            AgentRunStatus from = run.status();
            transition.accept(run, error, now());
            return finish(from, error.code(), quotaAction);
        }

        /** 전이 저장 → 쿼터 처리. 저장 충돌(동시 취소) 시 쿼터 처리 없이 재조회 결과. */
        private AgentRun finish(AgentRunStatus from, String reason, QuotaAction quotaAction) {
            if (!save(from, reason)) {
                return reloaded();
            }
            logConcluded(from);
            switch (quotaAction) {
                case CAPTURE -> capture();
                case RELEASE -> run.reservationId().ifPresent(this::release);
                case KEEP -> {
                    // OUTCOME_UNKNOWN: 대사 대상으로 예약 유지. REJECTED·QUEUED 실패: 예약 없음
                }
            }
            return run;
        }

        private void capture() {
            ReservationId reservationId = reservationId();
            try {
                quota.captureReservation(reservationId, run.usage(), context);
            } catch (DownstreamFailedException | DownstreamRejectedException e) {
                logQuotaFailure("quota_capture_failed", reservationId, e);
            }
        }

        private void release(ReservationId reservationId) {
            try {
                quota.releaseReservation(reservationId, context);
            } catch (DownstreamFailedException | DownstreamRejectedException e) {
                logQuotaFailure("quota_release_failed", reservationId, e);
            }
        }

        private boolean save(AgentRunStatus from, String reason) {
            return Boolean.TRUE.equals(transactions.execute(status -> runs.update(run, from, reason)));
        }

        private boolean saveWithStep(AgentStep step, String reason) {
            return Boolean.TRUE.equals(transactions.execute(status -> {
                if (!runs.update(run, AgentRunStatus.IN_PROGRESS, reason)) {
                    return false;
                }
                runs.addStep(step, reason);
                return true;
            }));
        }

        private void saveStep(AgentStep step, String reason) {
            transactions.execute(status -> runs.updateStep(step, AgentStepStatus.IN_PROGRESS, reason));
        }

        /** 조건부 갱신 충돌 후 저장 상태 (동시 취소 결과). */
        private AgentRun reloaded() {
            AgentRun current = runs.findById(run.id())
                    .orElseThrow(() -> new IllegalStateException("agent run " + run.id() + " disappeared"));
            EventLog.info(
                    log,
                    "agent_run_execution_stopped",
                    "run_id",
                    run.id(),
                    "workspace_id",
                    run.workspaceId(),
                    "status",
                    current.status());
            return current;
        }

        private ReservationId reservationId() {
            return run.reservationId()
                    .orElseThrow(() -> new IllegalStateException("agent run " + run.id() + " has no reservation"));
        }

        private Duration remaining() {
            return Duration.between(clock.instant(), deadline);
        }

        private ErrorDetail unexpectedRejection() {
            return new ErrorDetail(ErrorDetail.UPSTREAM_UNAVAILABLE, "upstream rejected the request");
        }

        private String toolError(ErrorDetail error) {
            return "tool error " + error.code() + ": " + error.message();
        }

        private void logConcluded(AgentRunStatus from) {
            EventLog.info(
                    log,
                    "agent_run_" + run.status().name().toLowerCase(Locale.ROOT),
                    "run_id",
                    run.id(),
                    "workspace_id",
                    run.workspaceId(),
                    "from_status",
                    from,
                    "error_code",
                    run.error().map(ErrorDetail::code).orElse(null),
                    "steps",
                    run.stepCount(),
                    "input_tokens",
                    run.usage().inputTokens(),
                    "output_tokens",
                    run.usage().outputTokens(),
                    "duration_ms",
                    Duration.between(run.createdAt(), clock.instant()).toMillis());
        }

        private void logFailed(DownstreamFailedException e) {
            EventLog.warn(
                    log,
                    "downstream_call_failed",
                    "run_id",
                    run.id(),
                    "server.service.name",
                    e.downstream().serviceName(),
                    "failure",
                    e.failure(),
                    "error_code",
                    e.toErrorDetail().code(),
                    "detail",
                    e.getMessage());
        }

        private void logRejected(DownstreamRejectedException e) {
            EventLog.info(
                    log,
                    "downstream_call_rejected",
                    "run_id",
                    run.id(),
                    "server.service.name",
                    e.downstream().serviceName(),
                    "http_status",
                    e.httpStatus(),
                    "error_code",
                    e.code());
        }

        private void logQuotaFailure(String event, ReservationId reservationId, RuntimeException e) {
            String code = switch (e) {
                case DownstreamFailedException failed -> failed.toErrorDetail().code();
                case DownstreamRejectedException rejected -> rejected.code();
                default -> ErrorDetail.INTERNAL_ERROR;
            };
            EventLog.warn(
                    log,
                    event,
                    "run_id",
                    run.id(),
                    "reservation_id",
                    reservationId,
                    "server.service.name",
                    "usage-service",
                    "error_code",
                    code,
                    "detail",
                    e.getMessage());
        }
    }

    /** 전이 메서드 참조 ({@code run.fail(error, now)} 형태). */
    @FunctionalInterface
    private interface TriConsumer<A, B, C> {
        void accept(A a, B b, C c);
    }
}
