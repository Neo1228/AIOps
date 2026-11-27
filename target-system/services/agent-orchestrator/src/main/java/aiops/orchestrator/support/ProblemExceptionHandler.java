package aiops.orchestrator.support;

import aiops.orchestrator.agent.domain.AgentNotFoundException;
import aiops.orchestrator.run.api.AgentRunNotSucceededException;
import aiops.orchestrator.run.application.IdempotencyKeyReusedException;
import aiops.orchestrator.run.application.IdempotencyRequestInProgressException;
import aiops.orchestrator.run.domain.AgentRunNotFoundException;
import aiops.orchestrator.run.domain.DownstreamFailedException;
import aiops.orchestrator.run.domain.DownstreamFailure;
import aiops.orchestrator.run.domain.DownstreamRejectedException;
import aiops.orchestrator.run.domain.ErrorDetail;
import aiops.servicekit.ErrorCategory;
import aiops.servicekit.IllegalStatusTransitionException;
import aiops.servicekit.MediaTypes;
import aiops.servicekit.Problem;
import jakarta.servlet.http.HttpServletRequest;
import java.util.regex.Matcher;
import java.util.regex.Pattern;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.http.HttpStatus;
import org.springframework.http.HttpStatusCode;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.http.converter.HttpMessageNotReadableException;
import org.springframework.web.ErrorResponse;
import org.springframework.web.bind.MethodArgumentNotValidException;
import org.springframework.web.bind.MissingRequestHeaderException;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.RestControllerAdvice;
import org.springframework.web.method.annotation.HandlerMethodValidationException;
import org.springframework.web.method.annotation.MethodArgumentTypeMismatchException;

/**
 * 예외 → RFC 9457 Problem 응답 매핑 (design-conventions §5.4, contracts/http/agent-orchestrator.openapi.yaml).
 *
 * <ul>
 *   <li>하위 정책 거절(QUOTA_EXCEEDED 429, WORKSPACE_NOT_FOUND 404): 코드 그대로 전달
 *   <li>하위 시스템 장애: timeout {@code 504 UPSTREAM_TIMEOUT}, 그 밖 {@code 502 UPSTREAM_UNAVAILABLE}. 하위 서비스 이름은 응답 대신
 *       로그 {@code server.service.name}
 *   <li>{@code instance}: Run 관련 실패는 {@code /v1/agent-runs/{run_id}}, 그 밖 요청 경로
 * </ul>
 */
@RestControllerAdvice
public class ProblemExceptionHandler {

    private static final Logger log = LoggerFactory.getLogger(ProblemExceptionHandler.class);
    private static final MediaType PROBLEM_JSON = MediaType.parseMediaType(MediaTypes.PROBLEM_JSON);
    private static final String RUNS_PATH = "/v1/agent-runs/";
    private static final Pattern RUN_PATH = Pattern.compile("^/v1/agent-runs/([0-9a-fA-F-]{36})(?:/cancel)?$");

    @ExceptionHandler(AgentRunNotSucceededException.class)
    ResponseEntity<Problem> runNotSucceeded(AgentRunNotSucceededException e, HttpServletRequest request) {
        ErrorDetail error = e.error();
        HttpStatus status = switch (error.code()) {
            case "QUOTA_EXCEEDED" -> HttpStatus.TOO_MANY_REQUESTS;
            case "WORKSPACE_NOT_FOUND" -> HttpStatus.NOT_FOUND;
            case ErrorDetail.UPSTREAM_TIMEOUT -> HttpStatus.GATEWAY_TIMEOUT;
            case ErrorDetail.UPSTREAM_UNAVAILABLE -> HttpStatus.BAD_GATEWAY;
            default -> HttpStatus.INTERNAL_SERVER_ERROR;
        };
        ErrorCode code =
                status == HttpStatus.INTERNAL_SERVER_ERROR ? ErrorCode.INTERNAL_ERROR : ErrorCode.valueOf(error.code());
        String detail = code == ErrorCode.INTERNAL_ERROR ? "internal error" : error.message();
        return problem(status, code, detail, RUNS_PATH + e.runId(), request);
    }

    @ExceptionHandler(AgentNotFoundException.class)
    ResponseEntity<Problem> agentNotFound(AgentNotFoundException e, HttpServletRequest request) {
        return problem(
                HttpStatus.NOT_FOUND, ErrorCode.AGENT_NOT_FOUND, "agent not found", request.getRequestURI(), request);
    }

    @ExceptionHandler(AgentRunNotFoundException.class)
    ResponseEntity<Problem> runNotFound(AgentRunNotFoundException e, HttpServletRequest request) {
        return problem(
                HttpStatus.NOT_FOUND,
                ErrorCode.AGENT_RUN_NOT_FOUND,
                "agent run not found",
                runInstance(request),
                request);
    }

    @ExceptionHandler(IllegalStatusTransitionException.class)
    ResponseEntity<Problem> illegalTransition(IllegalStatusTransitionException e, HttpServletRequest request) {
        return problem(
                HttpStatus.CONFLICT,
                ErrorCode.ILLEGAL_STATUS_TRANSITION,
                "agent run status " + e.from().name() + " does not allow " + e.to().name(),
                runInstance(request),
                request);
    }

    @ExceptionHandler(IdempotencyKeyReusedException.class)
    ResponseEntity<Problem> idempotencyKeyReused(IdempotencyKeyReusedException e, HttpServletRequest request) {
        return problem(
                HttpStatus.UNPROCESSABLE_CONTENT,
                ErrorCode.IDEMPOTENCY_KEY_REUSED,
                "idempotency key already used with a different request",
                request.getRequestURI(),
                request);
    }

    @ExceptionHandler(IdempotencyRequestInProgressException.class)
    ResponseEntity<Problem> idempotencyRequestInProgress(
            IdempotencyRequestInProgressException e, HttpServletRequest request) {
        return problem(
                HttpStatus.CONFLICT,
                ErrorCode.IDEMPOTENCY_REQUEST_IN_PROGRESS,
                "request with the same idempotency key is in progress",
                request.getRequestURI(),
                request);
    }

    /** 취소 후 예약 해제 실패 등 Run 밖 하위 장애. */
    @ExceptionHandler(DownstreamFailedException.class)
    ResponseEntity<Problem> downstreamFailed(DownstreamFailedException e, HttpServletRequest request) {
        boolean timedOut = e.failure() == DownstreamFailure.TIMED_OUT;
        ErrorCode code = timedOut ? ErrorCode.UPSTREAM_TIMEOUT : ErrorCode.UPSTREAM_UNAVAILABLE;
        log.atWarn()
                .setMessage("downstream call failed: {} {}")
                .addArgument(code)
                .addArgument(e.getMessage())
                .addKeyValue("event", "downstream_call_failed")
                .addKeyValue("error_code", code)
                .addKeyValue("server.service.name", e.downstream().serviceName())
                .addKeyValue("detail", e.getMessage())
                .log();
        HttpStatus status = timedOut ? HttpStatus.GATEWAY_TIMEOUT : HttpStatus.BAD_GATEWAY;
        return problem(status, code, e.getMessage(), runInstance(request), request);
    }

    /** 사가가 처리하지 않은 하위 거절 (하위 계약 위반). */
    @ExceptionHandler(DownstreamRejectedException.class)
    ResponseEntity<Problem> downstreamRejected(DownstreamRejectedException e, HttpServletRequest request) {
        log.atWarn()
                .setMessage("downstream call rejected: {}")
                .addArgument(e.code())
                .addKeyValue("event", "downstream_call_rejected")
                .addKeyValue("error_code", e.code())
                .addKeyValue("server.service.name", e.downstream().serviceName())
                .log();
        return problem(
                HttpStatus.BAD_GATEWAY,
                ErrorCode.UPSTREAM_UNAVAILABLE,
                "upstream rejected the request",
                runInstance(request),
                request);
    }

    @ExceptionHandler({
        MethodArgumentNotValidException.class,
        HandlerMethodValidationException.class,
        HttpMessageNotReadableException.class,
        MissingRequestHeaderException.class,
        MethodArgumentTypeMismatchException.class
    })
    ResponseEntity<Problem> invalidRequest(Exception e, HttpServletRequest request) {
        return problem(
                HttpStatus.BAD_REQUEST,
                ErrorCode.INVALID_REQUEST,
                "request does not match the API contract",
                request.getRequestURI(),
                request);
    }

    /** 그 밖의 예외. Spring MVC 오류(라우트 부재, 메서드·미디어 타입 불일치)는 상태 코드 유지. */
    @ExceptionHandler(Exception.class)
    ResponseEntity<Problem> unexpected(Exception e, HttpServletRequest request) {
        if (e instanceof ErrorResponse errorResponse
                && errorResponse.getStatusCode().is4xxClientError()) {
            return problem(
                    errorResponse.getStatusCode(),
                    ErrorCode.INVALID_REQUEST,
                    "request does not match the API contract",
                    request.getRequestURI(),
                    request);
        }
        log.error("request failed", e);
        return problem(
                HttpStatus.INTERNAL_SERVER_ERROR,
                ErrorCode.INTERNAL_ERROR,
                "internal error",
                request.getRequestURI(),
                request);
    }

    /** 요청 경로가 Run 경로면 {@code /v1/agent-runs/{run_id}}, 아니면 요청 경로. */
    private static String runInstance(HttpServletRequest request) {
        Matcher matcher = RUN_PATH.matcher(request.getRequestURI());
        return matcher.matches() ? RUNS_PATH + matcher.group(1) : request.getRequestURI();
    }

    private static ResponseEntity<Problem> problem(
            HttpStatusCode status, ErrorCode code, String detail, String instance, HttpServletRequest request) {
        ErrorCategory category =
                status.is4xxClientError() ? ErrorCategory.POLICY_REJECTION : ErrorCategory.SYSTEM_FAILURE;
        HttpStatus resolved = HttpStatus.resolve(status.value());
        String title = resolved == null ? "HTTP " + status.value() : resolved.getReasonPhrase();
        Object requestId = request.getAttribute(RequestIdFilter.ATTRIBUTE);
        Problem body = new Problem(
                Problem.ABOUT_BLANK,
                title,
                status.value(),
                detail,
                instance,
                code.name(),
                category,
                requestId == null ? null : requestId.toString(),
                null);
        return ResponseEntity.status(status).contentType(PROBLEM_JSON).body(body);
    }
}
