package aiops.chat.support;

import aiops.chat.conversation.application.IdempotencyKeyReusedException;
import aiops.chat.conversation.application.IdempotencyRequestInProgressException;
import aiops.chat.conversation.application.MessageExchangeFailedException;
import aiops.chat.conversation.domain.AgentOrchestratorFailedException;
import aiops.chat.conversation.domain.AgentRunRejectedException;
import aiops.chat.conversation.domain.ConversationNotFoundException;
import aiops.chat.conversation.domain.InvalidMessageException;
import aiops.chat.conversation.domain.InvalidPageTokenException;
import aiops.chat.conversation.domain.MessageErrorCode;
import aiops.servicekit.ErrorCategory;
import aiops.servicekit.MediaTypes;
import aiops.servicekit.Problem;
import jakarta.servlet.http.HttpServletRequest;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.dao.DataAccessResourceFailureException;
import org.springframework.dao.TransientDataAccessException;
import org.springframework.http.HttpStatus;
import org.springframework.http.HttpStatusCode;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.http.converter.HttpMessageNotReadableException;
import org.springframework.transaction.CannotCreateTransactionException;
import org.springframework.web.ErrorResponse;
import org.springframework.web.bind.MethodArgumentNotValidException;
import org.springframework.web.bind.MissingRequestHeaderException;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.RestControllerAdvice;
import org.springframework.web.method.annotation.HandlerMethodValidationException;
import org.springframework.web.method.annotation.MethodArgumentTypeMismatchException;

/**
 * 예외 → RFC 9457 Problem 응답 매핑 (design-conventions §5.4, contracts/http/common.yaml {@code ErrorCode}).
 *
 * <p>{@code detail}은 증상만 기재, 원인 추측·하위 서비스 이름 금지. 하위 정책 거절(AGENT_NOT_FOUND, WORKSPACE_NOT_FOUND,
 * QUOTA_EXCEEDED)은 같은 코드·상태 전달. 하위 시스템 장애: timeout {@code 504 UPSTREAM_TIMEOUT}, 연결 실패·503 응답
 * {@code 503 UPSTREAM_UNAVAILABLE}, 그 밖의 오류 응답 {@code 502 UPSTREAM_UNAVAILABLE}. 하위 서비스 식별은 로그
 * {@code server.service.name} 한정 (ConversationService 사건 로그).
 */
@RestControllerAdvice
public class ProblemExceptionHandler {

    private static final Logger log = LoggerFactory.getLogger(ProblemExceptionHandler.class);
    private static final MediaType PROBLEM_JSON = MediaType.parseMediaType(MediaTypes.PROBLEM_JSON);

    @ExceptionHandler(InvalidMessageException.class)
    ResponseEntity<Problem> invalidMessage(InvalidMessageException e, HttpServletRequest request) {
        return problem(HttpStatus.BAD_REQUEST, ErrorCode.INVALID_MESSAGE, e.getMessage(), request);
    }

    @ExceptionHandler(ConversationNotFoundException.class)
    ResponseEntity<Problem> conversationNotFound(ConversationNotFoundException e, HttpServletRequest request) {
        return problem(HttpStatus.NOT_FOUND, ErrorCode.CONVERSATION_NOT_FOUND, "conversation not found", request);
    }

    @ExceptionHandler(AgentRunRejectedException.class)
    ResponseEntity<Problem> agentRunRejected(AgentRunRejectedException e, HttpServletRequest request) {
        return messageFailed(e.rejection().errorCode(), e.getMessage(), request);
    }

    @ExceptionHandler(AgentOrchestratorFailedException.class)
    ResponseEntity<Problem> agentOrchestratorFailed(AgentOrchestratorFailedException e, HttpServletRequest request) {
        HttpStatus status = switch (e.failure()) {
            case TIMED_OUT -> HttpStatus.GATEWAY_TIMEOUT;
            case UNAVAILABLE -> HttpStatus.SERVICE_UNAVAILABLE;
            case ERROR_RESPONSE -> HttpStatus.BAD_GATEWAY;
        };
        return problem(status, ErrorCode.valueOf(e.failure().errorCode().name()), e.getMessage(), request);
    }

    /** 멱등 재요청: 기록된 오류 코드의 대표 상태로 응답 (UPSTREAM_UNAVAILABLE은 502, ADR-0009). */
    @ExceptionHandler(MessageExchangeFailedException.class)
    ResponseEntity<Problem> messageExchangeFailed(MessageExchangeFailedException e, HttpServletRequest request) {
        return messageFailed(e.error().code(), e.error().message(), request);
    }

    @ExceptionHandler(IdempotencyKeyReusedException.class)
    ResponseEntity<Problem> idempotencyKeyReused(IdempotencyKeyReusedException e, HttpServletRequest request) {
        return problem(
                HttpStatus.UNPROCESSABLE_CONTENT,
                ErrorCode.IDEMPOTENCY_KEY_REUSED,
                "idempotency key already used with a different request",
                request);
    }

    @ExceptionHandler(IdempotencyRequestInProgressException.class)
    ResponseEntity<Problem> idempotencyRequestInProgress(
            IdempotencyRequestInProgressException e, HttpServletRequest request) {
        return problem(
                HttpStatus.CONFLICT,
                ErrorCode.IDEMPOTENCY_REQUEST_IN_PROGRESS,
                "request with the same idempotency key is in progress",
                request);
    }

    @ExceptionHandler({
        MethodArgumentNotValidException.class,
        HandlerMethodValidationException.class,
        HttpMessageNotReadableException.class,
        MissingRequestHeaderException.class,
        MethodArgumentTypeMismatchException.class,
        InvalidPageTokenException.class
    })
    ResponseEntity<Problem> invalidRequest(Exception e, HttpServletRequest request) {
        return problem(
                HttpStatus.BAD_REQUEST, ErrorCode.INVALID_REQUEST, "request does not match the API contract", request);
    }

    /** DB 연결 획득 실패(트랜잭션 시작 포함)·일시 오류. */
    @ExceptionHandler({
        DataAccessResourceFailureException.class,
        TransientDataAccessException.class,
        CannotCreateTransactionException.class
    })
    ResponseEntity<Problem> databaseUnavailable(RuntimeException e, HttpServletRequest request) {
        log.warn("request failed on database access: {}", e.toString());
        return problem(
                HttpStatus.SERVICE_UNAVAILABLE,
                ErrorCode.UPSTREAM_UNAVAILABLE,
                "service temporarily unavailable",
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
                    request);
        }
        log.error("request failed", e);
        return problem(HttpStatus.INTERNAL_SERVER_ERROR, ErrorCode.INTERNAL_ERROR, "internal error", request);
    }

    private static ResponseEntity<Problem> messageFailed(
            MessageErrorCode code, String detail, HttpServletRequest request) {
        HttpStatus status = switch (code) {
            case AGENT_NOT_FOUND, WORKSPACE_NOT_FOUND -> HttpStatus.NOT_FOUND;
            case QUOTA_EXCEEDED -> HttpStatus.TOO_MANY_REQUESTS;
            case UPSTREAM_TIMEOUT -> HttpStatus.GATEWAY_TIMEOUT;
            case UPSTREAM_UNAVAILABLE -> HttpStatus.BAD_GATEWAY;
            case INTERNAL_ERROR -> HttpStatus.INTERNAL_SERVER_ERROR;
        };
        return problem(status, ErrorCode.valueOf(code.name()), detail, request);
    }

    private static ResponseEntity<Problem> problem(
            HttpStatusCode status, ErrorCode code, String detail, HttpServletRequest request) {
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
                request.getRequestURI(),
                code.name(),
                category,
                requestId == null ? null : requestId.toString(),
                null);
        return ResponseEntity.status(status).contentType(PROBLEM_JSON).body(body);
    }
}
