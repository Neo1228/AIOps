package aiops.target.usage.web;

import aiops.target.shared.kernel.IllegalStatusTransitionException;
import aiops.target.shared.web.ProblemDetail;
import aiops.target.shared.web.ProblemExceptionHandler;
import aiops.target.usage.quota.domain.QuotaExceededException;
import aiops.target.usage.quota.domain.WorkspaceNotFoundException;
import aiops.target.usage.reservation.domain.QuotaReservationNotFoundException;
import jakarta.servlet.http.HttpServletRequest;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.dao.DataAccessResourceFailureException;
import org.springframework.dao.TransientDataAccessException;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.http.converter.HttpMessageNotReadableException;
import org.springframework.transaction.CannotCreateTransactionException;
import org.springframework.web.bind.MethodArgumentNotValidException;
import org.springframework.web.bind.MissingRequestHeaderException;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.RestControllerAdvice;
import org.springframework.web.method.annotation.HandlerMethodValidationException;
import org.springframework.web.method.annotation.MethodArgumentTypeMismatchException;

/**
 * 예외 → RFC 9457 Problem 응답 매핑 (design-conventions §5.4, contracts/http/common.yaml {@code ErrorCode}).
 *
 * <p>{@code detail}은 증상만 기재, 원인 추측 금지. 자기 DB 연결 획득 실패·일시 오류는 상위 장애가 아닌 자기 장애로
 * 분류해 {@code 500 INTERNAL_ERROR} (계약 usage-service.openapi.yaml 500), 로그에 {@code event=db_access_failed} 기록 [G-15].
 */
@RestControllerAdvice
public class UsageServiceProblemExceptionHandler extends ProblemExceptionHandler {

    private static final Logger log = LoggerFactory.getLogger(UsageServiceProblemExceptionHandler.class);

    @ExceptionHandler(QuotaExceededException.class)
    ResponseEntity<ProblemDetail> quotaExceeded(QuotaExceededException e, HttpServletRequest request) {
        return problem(HttpStatus.TOO_MANY_REQUESTS, ErrorCode.QUOTA_EXCEEDED, "workspace quota exceeded", request);
    }

    @ExceptionHandler(WorkspaceNotFoundException.class)
    ResponseEntity<ProblemDetail> workspaceNotFound(WorkspaceNotFoundException e, HttpServletRequest request) {
        return problem(HttpStatus.NOT_FOUND, ErrorCode.WORKSPACE_NOT_FOUND, "workspace not found", request);
    }

    @ExceptionHandler(QuotaReservationNotFoundException.class)
    ResponseEntity<ProblemDetail> reservationNotFound(QuotaReservationNotFoundException e, HttpServletRequest request) {
        return problem(HttpStatus.NOT_FOUND, ErrorCode.RESERVATION_NOT_FOUND, "quota reservation not found", request);
    }

    @ExceptionHandler(IllegalStatusTransitionException.class)
    ResponseEntity<ProblemDetail> illegalTransition(IllegalStatusTransitionException e, HttpServletRequest request) {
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
    ResponseEntity<ProblemDetail> invalidRequest(Exception e, HttpServletRequest request) {
        return problem(
                HttpStatus.BAD_REQUEST, ErrorCode.INVALID_REQUEST, "request does not match the API contract", request);
    }

    /** DB 연결 획득 실패(트랜잭션 시작 포함)·일시 오류. */
    @ExceptionHandler({
        DataAccessResourceFailureException.class,
        TransientDataAccessException.class,
        CannotCreateTransactionException.class
    })
    ResponseEntity<ProblemDetail> databaseUnavailable(RuntimeException e, HttpServletRequest request) {
        log.warn("event=db_access_failed db.system=postgresql exception={}", e.toString());
        return problem(HttpStatus.INTERNAL_SERVER_ERROR, ErrorCode.INTERNAL_ERROR, "internal error", request);
    }
}
