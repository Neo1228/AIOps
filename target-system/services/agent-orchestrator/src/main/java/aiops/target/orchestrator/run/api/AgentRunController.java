package aiops.target.orchestrator.run.api;

import aiops.target.orchestrator.run.application.AgentRunSaga;
import aiops.target.orchestrator.run.application.AgentRunService;
import aiops.target.orchestrator.run.application.CreateAgentRunCommand;
import aiops.target.orchestrator.run.domain.AgentRun;
import aiops.target.orchestrator.run.domain.AgentRunId;
import aiops.target.orchestrator.run.domain.IdempotencyKey;
import aiops.target.shared.web.StandardHeaders;
import jakarta.validation.Valid;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Pattern;
import jakarta.validation.constraints.Size;
import java.net.URI;
import java.util.Optional;
import java.util.UUID;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestHeader;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

/** 계약 contracts/http/agent-orchestrator.openapi.yaml {@code agent-runs}. */
@RestController
@RequestMapping("/v1/agent-runs")
public class AgentRunController {

    /** W3C traceparent 형식. */
    static final String TRACEPARENT_FORMAT = "^[0-9a-f]{2}-[0-9a-f]{32}-[0-9a-f]{16}-[0-9a-f]{2}$";

    private final AgentRunSaga saga;
    private final AgentRunService service;

    public AgentRunController(AgentRunSaga saga, AgentRunService service) {
        this.saga = saga;
        this.service = service;
    }

    /**
     * operationId {@code createAgentRun}. 동기 실행. 201: COMPLETED·INCOMPLETE·CANCELLED, 그 밖 Run 오류 기준 Problem. 같은 멱등
     * 키·같은 본문 재요청은 같은 응답.
     */
    @PostMapping
    public ResponseEntity<AgentRunResponse> createAgentRun(
            @RequestHeader(StandardHeaders.IDEMPOTENCY_KEY) @NotBlank @Size(max = IdempotencyKey.MAX_LENGTH)
                    String idempotencyKey,
            @RequestHeader(name = StandardHeaders.TRACEPARENT, required = false) @Pattern(regexp = TRACEPARENT_FORMAT)
                    String traceparent,
            @Valid @RequestBody CreateAgentRunRequest request) {
        AgentRun run = saga.createAgentRun(new CreateAgentRunCommand(
                request.toDomain(), new IdempotencyKey(idempotencyKey), Optional.ofNullable(traceparent)));
        return switch (run.status()) {
            case COMPLETED, INCOMPLETE, CANCELLED ->
                ResponseEntity.created(URI.create("/v1/agent-runs/" + run.id())).body(AgentRunResponse.from(run));
            default -> throw new AgentRunNotSucceededException(run);
        };
    }

    /** operationId {@code getAgentRun}. */
    @GetMapping("/{runId}")
    public AgentRunResponse getAgentRun(@PathVariable("runId") UUID runId) {
        return AgentRunResponse.from(service.getAgentRun(new AgentRunId(runId)));
    }

    /** operationId {@code cancelAgentRun}. 이미 CANCELLED면 200 (예약 해제 재시도). */
    @PostMapping("/{runId}/cancel")
    public AgentRunResponse cancelAgentRun(
            @PathVariable("runId") UUID runId,
            @RequestHeader(name = StandardHeaders.TRACEPARENT, required = false) @Pattern(regexp = TRACEPARENT_FORMAT)
                    String traceparent) {
        return AgentRunResponse.from(service.cancelAgentRun(new AgentRunId(runId), Optional.ofNullable(traceparent)));
    }
}
