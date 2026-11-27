package aiops.usage.support;

import aiops.servicekit.ErrorCategory;
import aiops.servicekit.IllegalStatusTransitionException;
import aiops.servicekit.MediaTypes;
import aiops.servicekit.Problem;
import aiops.usage.quota.domain.QuotaExceededException;
import aiops.usage.quota.domain.WorkspaceNotFoundException;
import aiops.usage.reservation.application.IdempotencyRequestInProgressException;
import aiops.usage.reservation.domain.IdempotencyKeyReusedException;
import aiops.usage.reservation.domain.QuotaReservationNotFoundException;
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
 * <p>{@code detail}은 증상만 기재, 원인 추측 금지. DB 연결 획득 실패·일시 오류는 {@code 503 UPSTREAM_UNAVAILABLE}.
 */
@RestControllerAdvice
public class ProblemExceptionHandler {

    private static final Logger log = LoggerFactory.getLogger(ProblemExceptionHandler.class);
    private static final MediaType PROBLEM_JSON = MediaType.parseMediaType(MediaTypes.PROBLEM_JSON);

    @ExceptionHandler(QuotaExceededException.class)
    ResponseEntity<Problem> quotaExceeded(QuotaExceededException e, HttpServletRequest request) {
        return problem(HttpStatus.TOO_MANY_REQUESTS, ErrorCode.QUOTA_EXCEEDED, "workspace quota exceeded", request);
    }

    @ExceptionHandler(WorkspaceNotFoundException.class)
    ResponseEntity<Problem> workspaceNotFound(WorkspaceNotFoundException e, HttpServletRequest request) {
        return problem(HttpStatus.NOT_FOUND, ErrorCode.WORKSPACE_NOT_FOUND, "workspace not found", request);
    }

    @ExceptionHandler(QuotaReservationNotFoundException.class)
    ResponseEntity<Problem> reservationNotFound(QuotaReservationNotFoundException e, HttpServletRequest request) {
        return problem(HttpStatus.NOT_FOUND, ErrorCode.RESERVATION_NOT_FOUND, "quota reservation not found", request);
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

    @ExceptionHandler(IllegalStatusTransitionException.class)
    ResponseEntity<Problem> illegalTransition(IllegalStatusTransitionException e, HttpServletRequest request) {
        String detail = "status " + e.from().name() + " does not allow transition to " + e.to().name();
        return problem(HttpStatus.CONFLICT, ErrorCode.ILLEGAL_STATUS_TRANSITION, detail, request);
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
