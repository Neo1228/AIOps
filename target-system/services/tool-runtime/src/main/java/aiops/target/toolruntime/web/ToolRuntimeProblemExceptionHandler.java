package aiops.target.toolruntime.web;

import aiops.target.shared.web.ProblemDetail;
import aiops.target.shared.web.ProblemExceptionHandler;
import aiops.target.toolruntime.execution.domain.InvalidBatchRequestException;
import aiops.target.toolruntime.execution.domain.ToolExecutionFailedException;
import aiops.target.toolruntime.execution.domain.ToolExecutionQueueFullException;
import aiops.target.toolruntime.execution.domain.ToolExecutionTimeoutException;
import aiops.target.toolruntime.tool.domain.InvalidToolInputException;
import aiops.target.toolruntime.tool.domain.ToolNotFoundException;
import io.lettuce.core.RedisException;
import jakarta.servlet.http.HttpServletRequest;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.http.converter.HttpMessageNotReadableException;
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
public class ToolRuntimeProblemExceptionHandler extends ProblemExceptionHandler {

    private static final Logger log = LoggerFactory.getLogger(ProblemExceptionHandler.class);

    @ExceptionHandler(ToolNotFoundException.class)
    ResponseEntity<ProblemDetail> toolNotFound(ToolNotFoundException e, HttpServletRequest request) {
        return problem(HttpStatus.NOT_FOUND, ErrorCode.TOOL_NOT_FOUND, e.getMessage(), request);
    }

    @ExceptionHandler(InvalidBatchRequestException.class)
    ResponseEntity<ProblemDetail> invalidBatchRequest(InvalidBatchRequestException e, HttpServletRequest request) {
        return problem(HttpStatus.BAD_REQUEST, ErrorCode.INVALID_REQUEST, e.getMessage(), request);
    }

    @ExceptionHandler(InvalidToolInputException.class)
    ResponseEntity<ProblemDetail> invalidToolInput(InvalidToolInputException e, HttpServletRequest request) {
        return problem(HttpStatus.UNPROCESSABLE_CONTENT, ErrorCode.INVALID_TOOL_INPUT, e.getMessage(), request);
    }

    @ExceptionHandler(RedisException.class)
    ResponseEntity<ProblemDetail> redisUnavailable(RedisException e, HttpServletRequest request) {
        log.warn("idempotency store unavailable: {}", e.toString());
        return problem(
                HttpStatus.SERVICE_UNAVAILABLE,
                ErrorCode.UPSTREAM_UNAVAILABLE,
                "idempotency store unavailable",
                request);
    }

    @ExceptionHandler(ToolExecutionTimeoutException.class)
    ResponseEntity<ProblemDetail> toolExecutionTimeout(ToolExecutionTimeoutException e, HttpServletRequest request) {
        return problem(
                HttpStatus.GATEWAY_TIMEOUT, ErrorCode.TOOL_EXECUTION_TIMEOUT, "tool execution timed out", request);
    }

    /** 실행 대기열 포화: 실행 미시작. 호출 측 재시도 판단 대상. */
    @ExceptionHandler(ToolExecutionQueueFullException.class)
    ResponseEntity<ProblemDetail> toolExecutionQueueFull(
            ToolExecutionQueueFullException e, HttpServletRequest request) {
        return problem(
                HttpStatus.SERVICE_UNAVAILABLE,
                ErrorCode.UPSTREAM_UNAVAILABLE,
                "tool execution queue is full",
                request);
    }

    @ExceptionHandler(ToolExecutionFailedException.class)
    ResponseEntity<ProblemDetail> toolExecutionFailed(ToolExecutionFailedException e, HttpServletRequest request) {
        return problem(HttpStatus.BAD_GATEWAY, ErrorCode.TOOL_EXECUTION_FAILED, "tool execution failed", request);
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
}
