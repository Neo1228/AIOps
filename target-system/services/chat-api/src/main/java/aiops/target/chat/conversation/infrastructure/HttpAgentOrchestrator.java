package aiops.target.chat.conversation.infrastructure;

import aiops.target.chat.conversation.domain.AgentOrchestrator;
import aiops.target.chat.conversation.domain.AgentOrchestratorFailedException;
import aiops.target.chat.conversation.domain.AgentReply;
import aiops.target.chat.conversation.domain.AgentRunId;
import aiops.target.chat.conversation.domain.AgentRunRejectedException;
import aiops.target.chat.conversation.domain.AgentRunRejection;
import aiops.target.chat.conversation.domain.AgentRunRequest;
import aiops.target.chat.conversation.domain.DownstreamFailure;
import aiops.target.shared.web.HeaderNames;
import aiops.target.shared.web.client.JdkHttpClients;
import aiops.target.shared.web.client.OutboundFailure;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.time.Duration;
import java.util.Objects;
import java.util.Optional;
import java.util.Set;
import java.util.UUID;
import java.util.regex.Matcher;
import java.util.regex.Pattern;
import tools.jackson.core.JacksonException;
import tools.jackson.databind.DeserializationFeature;
import tools.jackson.databind.json.JsonMapper;

/**
 * agent-orchestrator HTTP 클라이언트: {@code POST {base-url}/v1/agent-runs} (동기 실행).
 *
 * <ul>
 *   <li>격벽: 이 하위 서비스 전용 JDK {@link HttpClient} 인스턴스 (커넥션 풀·실행 스레드 분리)
 *   <li>timeout: connect timeout은 클라이언트, read timeout은 요청 전체(연결·응답 헤더·본문 수신) 상한
 *   <li>재시도 없음: Agent Run은 모델 호출 포함 (Phase 0 모델 호출 재시도 금지)
 *   <li>멱등 키: 사용자 메시지 ID (같은 메시지의 Run 중복 생성 방지)
 *   <li>정책 거절 전달: 404 AGENT_NOT_FOUND·WORKSPACE_NOT_FOUND, 429 QUOTA_EXCEEDED. 그 밖의 응답은 시스템 장애
 * </ul>
 */
public final class HttpAgentOrchestrator implements AgentOrchestrator {

    static final String AGENT_RUNS_PATH = "/v1/agent-runs";

    /** 응답 본문으로 인정하는 종료 상태 (계약: 201은 COMPLETED 또는 INCOMPLETE). */
    private static final Set<String> REPLY_STATUSES = Set.of("COMPLETED", "INCOMPLETE");

    private static final Pattern RUN_INSTANCE = Pattern.compile("^/v1/agent-runs/([0-9a-fA-F-]{36})$");

    private final URI endpoint;
    private final Duration readTimeout;
    private final HttpClient httpClient;
    private final JsonMapper jsonMapper;

    public HttpAgentOrchestrator(URI baseUrl, Duration connectTimeout, Duration readTimeout) {
        Objects.requireNonNull(baseUrl, "baseUrl must not be null");
        requirePositive(connectTimeout, "connectTimeout");
        this.readTimeout = requirePositive(readTimeout, "readTimeout");
        this.endpoint = URI.create(baseUrl.toString().replaceAll("/+$", "") + AGENT_RUNS_PATH);
        this.httpClient = JdkHttpClients.create(connectTimeout);
        this.jsonMapper = JsonMapper.builder()
                .disable(DeserializationFeature.FAIL_ON_UNKNOWN_PROPERTIES)
                .build();
    }

    /** 적용 중인 read timeout. */
    public Duration readTimeout() {
        return readTimeout;
    }

    @Override
    public AgentReply createAgentRun(AgentRunRequest request) {
        HttpRequest httpRequest = HttpRequest.newBuilder(endpoint)
                .timeout(readTimeout)
                .header("Content-Type", "application/json")
                .header("Accept", "application/json")
                .header(HeaderNames.IDEMPOTENCY_KEY, request.messageId().toString())
                .header(HeaderNames.BAGGAGE, "workspace_id=" + request.workspaceId())
                .POST(HttpRequest.BodyPublishers.ofByteArray(jsonMapper.writeValueAsBytes(toBody(request))))
                .build();
        HttpResponse<byte[]> response = send(httpRequest);
        int status = response.statusCode();
        if (status == 201) {
            return toReply(response.body());
        }
        throw errorResponse(status, response.body());
    }

    /** 요청 전체 상한 = read timeout. 상한 경과 시 교환 취소 후 TIMED_OUT (본문 정체의 무기한 스레드 점유 방지). */
    private HttpResponse<byte[]> send(HttpRequest request) {
        try {
            return JdkHttpClients.send(httpClient, request, readTimeout);
        } catch (OutboundFailure e) {
            throw failureOf(e);
        }
    }

    private static AgentOrchestratorFailedException failureOf(OutboundFailure e) {
        DownstreamFailure failure = switch (e.kind()) {
            case CONNECT_TIMED_OUT, CONNECTION_FAILED, INTERRUPTED -> DownstreamFailure.UNAVAILABLE;
            case TIMED_OUT -> DownstreamFailure.TIMED_OUT;
            case NO_RESPONSE, OTHER -> DownstreamFailure.ERROR_RESPONSE;
        };
        return failure(failure, Optional.empty(), e.getMessage(), e);
    }

    private RuntimeException errorResponse(int status, byte[] body) {
        Optional<AgentRunBodies.ProblemDetail> problem = readProblem(body);
        String code = problem.map(AgentRunBodies.ProblemDetail::code).orElse(null);
        Optional<AgentRunId> runId =
                problem.map(AgentRunBodies.ProblemDetail::instance).flatMap(HttpAgentOrchestrator::runIdOf);
        if (status == 404 && "AGENT_NOT_FOUND".equals(code)) {
            return new AgentRunRejectedException(AgentRunRejection.AGENT_NOT_FOUND, runId, "agent not found");
        }
        if (status == 404 && "WORKSPACE_NOT_FOUND".equals(code)) {
            return new AgentRunRejectedException(AgentRunRejection.WORKSPACE_NOT_FOUND, runId, "workspace not found");
        }
        if (status == 429 && "QUOTA_EXCEEDED".equals(code)) {
            return new AgentRunRejectedException(AgentRunRejection.QUOTA_EXCEEDED, runId, "workspace quota exceeded");
        }
        DownstreamFailure failure = switch (status) {
            case 503 -> DownstreamFailure.UNAVAILABLE;
            case 504 -> DownstreamFailure.TIMED_OUT;
            default -> DownstreamFailure.ERROR_RESPONSE;
        };
        String symptom = failure == DownstreamFailure.TIMED_OUT
                ? "upstream request timed out"
                : "upstream responded with status " + status;
        return failure(failure, runId, symptom, null);
    }

    private Optional<AgentRunBodies.ProblemDetail> readProblem(byte[] body) {
        try {
            return Optional.ofNullable(jsonMapper.readValue(body, AgentRunBodies.ProblemDetail.class));
        } catch (JacksonException e) {
            return Optional.empty();
        }
    }

    private AgentReply toReply(byte[] body) {
        AgentRunBodies.AgentRun run;
        try {
            run = jsonMapper.readValue(body, AgentRunBodies.AgentRun.class);
        } catch (JacksonException e) {
            throw failure(
                    DownstreamFailure.ERROR_RESPONSE,
                    Optional.empty(),
                    "upstream returned unreadable response body",
                    e);
        }
        if (run == null || run.runId() == null) {
            throw failure(DownstreamFailure.ERROR_RESPONSE, Optional.empty(), "upstream response misses run_id", null);
        }
        AgentRunId runId = new AgentRunId(run.runId());
        if (!REPLY_STATUSES.contains(run.status())) {
            throw failure(
                    DownstreamFailure.ERROR_RESPONSE,
                    Optional.of(runId),
                    "upstream run ended with status " + run.status(),
                    null);
        }
        if (run.output() == null || run.output().content() == null) {
            return AgentReply.incomplete(runId, run.incompleteReason() == null ? "UNKNOWN" : run.incompleteReason());
        }
        if ("INCOMPLETE".equals(run.status()) && "MAX_STEPS_EXCEEDED".equals(run.incompleteReason())) {
            return AgentReply.stepLimited(runId, run.output().content());
        }
        if ("INCOMPLETE".equals(run.status()) && "OUTPUT_LIMIT_REACHED".equals(run.incompleteReason())) {
            return AgentReply.outputLimited(runId, run.output().content());
        }
        return AgentReply.completed(runId, run.output().content());
    }

    private static AgentRunBodies.CreateAgentRunRequest toBody(AgentRunRequest request) {
        return new AgentRunBodies.CreateAgentRunRequest(
                request.workspaceId().value(),
                request.agentId().value(),
                request.conversationId().value(),
                request.messageId().value(),
                request.inputMessages().stream()
                        .map(m -> new AgentRunBodies.InputMessage(m.role().name(), m.content()))
                        .toList());
    }

    /** 실패 Problem의 {@code instance}({@code /v1/agent-runs/{run_id}})에서 Run 식별자 추출. */
    static Optional<AgentRunId> runIdOf(String instance) {
        if (instance == null) {
            return Optional.empty();
        }
        Matcher matcher = RUN_INSTANCE.matcher(instance);
        if (!matcher.matches()) {
            return Optional.empty();
        }
        try {
            return Optional.of(new AgentRunId(UUID.fromString(matcher.group(1))));
        } catch (IllegalArgumentException e) {
            return Optional.empty();
        }
    }

    private static AgentOrchestratorFailedException failure(
            DownstreamFailure failure, Optional<AgentRunId> runId, String symptom, Throwable cause) {
        return new AgentOrchestratorFailedException(failure, runId, symptom, cause);
    }

    private static Duration requirePositive(Duration value, String name) {
        Objects.requireNonNull(value, name + " must not be null");
        if (value.isNegative() || value.isZero()) {
            throw new IllegalArgumentException(name + " must be positive");
        }
        return value;
    }
}
