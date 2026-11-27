package aiops.toolruntime.support;

import aiops.servicekit.ErrorCategory;
import aiops.servicekit.MediaTypes;
import aiops.servicekit.Problem;
import aiops.toolruntime.execution.application.IdempotencyRequestInProgressException;
import aiops.toolruntime.execution.domain.IdempotencyKeyReusedException;
import aiops.toolruntime.execution.domain.ToolExecutionFailedException;
import aiops.toolruntime.execution.domain.ToolExecutionTimeoutException;
import aiops.toolruntime.tool.domain.InvalidToolInputException;
import aiops.toolruntime.tool.domain.ToolNotFoundException;
import jakarta.servlet.http.HttpServletRequest;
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
 * 예외 → RFC 9457 Problem 응답 매핑 (design-conventions §5.4, contracts/http/tool-runtime.openapi.yaml).
 *
 * <p>{@code detail}은 증상만 기재, 원인 추측 금지. 입력 오류의 {@code detail}은 위반 위치와 증상 (예: {@code arguments.expression:
 * divides by zero}).
 */
@RestControllerAdvice
public class ProblemExceptionHandler {

    private static final Logger log = LoggerFactory.getLogger(ProblemExceptionHandler.class);
    private static final MediaType PROBLEM_JSON = MediaType.parseMediaType(MediaTypes.PROBLEM_JSON);

    @ExceptionHandler(ToolNotFoundException.class)
    ResponseEntity<Problem> toolNotFound(ToolNotFoundException e, HttpServletRequest request) {
        return problem(HttpStatus.NOT_FOUND, ErrorCode.TOOL_NOT_FOUND, e.getMessage(), request);
    }

    @ExceptionHandler(InvalidToolInputException.class)
    ResponseEntity<Problem> invalidToolInput(InvalidToolInputException e, HttpServletRequest request) {
        return problem(HttpStatus.UNPROCESSABLE_CONTENT, ErrorCode.INVALID_TOOL_INPUT, e.getMessage(), request);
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

    @ExceptionHandler(ToolExecutionTimeoutException.class)
    ResponseEntity<Problem> toolExecutionTimeout(ToolExecutionTimeoutException e, HttpServletRequest request) {
        return problem(
                HttpStatus.GATEWAY_TIMEOUT, ErrorCode.TOOL_EXECUTION_TIMEOUT, "tool execution timed out", request);
    }

    @ExceptionHandler(ToolExecutionFailedException.class)
    ResponseEntity<Problem> toolExecutionFailed(ToolExecutionFailedException e, HttpServletRequest request) {
        return problem(HttpStatus.BAD_GATEWAY, ErrorCode.TOOL_EXECUTION_FAILED, "tool execution failed", request);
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
