package aiops.target.toolruntime.tool.domain;

/**
 * 툴 입력 오류: 스키마 불일치 또는 입력 의미 오류(0으로 나누기, 미지원 시간대). HTTP {@code 422 INVALID_TOOL_INPUT}.
 *
 * <p>메시지는 위반 위치와 증상만 기재 (예: {@code arguments.expression: is required}). 응답 {@code detail}로 노출.
 */
public class InvalidToolInputException extends RuntimeException {

    private static final long serialVersionUID = 1L;

    public InvalidToolInputException(String message) {
        super(message);
    }
}
