package aiops.target.orchestrator.run.application.tool;

import aiops.target.orchestrator.run.domain.ErrorDetail;
import aiops.target.orchestrator.run.domain.ToolCall;
import java.util.Optional;

/**
 * 도구 호출 정책 인터셉터. 실행 전 호출 스냅숏을 검사하고 위반 시 오류를 반환한다.
 *
 * <p>Apache-2.0 AgentScope Java {@code ToolCallInterceptor}의 아이디어를 동기 사가에 맞게 축소 이식했다. 원본은
 * Reactor {@code Mono} 체인이며, 이 저장소는 블로킹 사가이므로 {@link Optional} 위반 결과로 단순화했다.
 * 구현은 상태를 가지지 않는다.
 */
@FunctionalInterface
public interface ToolCallPolicy {

    Optional<ErrorDetail> violation(ToolCall call, String userInput);

    /** 체인 실행 순서: 큰 값이 바깥(먼저 검사). 같은 값은 등록 순서. */
    default int order() {
        return 1;
    }
}
