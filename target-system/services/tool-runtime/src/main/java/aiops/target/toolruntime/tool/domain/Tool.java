package aiops.target.toolruntime.tool.domain;

import aiops.target.shared.kernel.InvalidToolInputException;
import aiops.target.shared.kernel.ToolName;
import java.util.Map;

/** 실행 가능한 툴 하나. 구현체의 레지스트리 등록 = 허용 목록 포함. */
public interface Tool {

    ToolName name();

    /** 모델에 노출하는 툴 설명. */
    String description();

    InputSchema inputSchema();

    /**
     * 툴 실행. 입력은 {@link #inputSchema()} 검증 완료 상태.
     *
     * <p>입력 의미 오류(예: 0으로 나누기, 미지원 시간대)는 {@link InvalidToolInputException}. 그 밖의 예외는 실행 실패로 분류.
     * 실행 timeout 시 스레드 인터럽트 발생.
     *
     * @return JSON 객체로 직렬화할 결과 (값: String, Number, Boolean, List, Map)
     */
    Map<String, Object> execute(ToolArguments arguments);
}
