package aiops.target.orchestrator.run.application.tool;

import aiops.target.orchestrator.run.domain.ToolCall;

/**
 * 도구 실행 수명주기 콜백: 실행 시작 전 1회, 종료(성공·실패·정책 거절) 후 1회. 구현은 관측·기록용이며 사가 동작에 영향을 주지
 * 않는다.
 *
 * <p>출처: AgentScope Java {@code ToolExecutionCallback} (Apache License 2.0,
 * https://github.com/agentscope-ai/agentscope-java), Copyright 2024-2026 the original author or authors. 원본은 Reactor
 * {@code Mono} 기반 비동기 콜백이며, 이 저장소의 블로킹 사가에 맞게 동기 메서드·stepId 전달·결과 요약 문자열로 축소한
 * 파생물이다. 원본 파일을 그대로 복사하지 않았다.
 *
 * <p>기본 메서드는 아무 동작도 하지 않는다. 콜백에서 던진 예외는 사가가 기록만 하고 무시한다.
 */
public interface ToolExecutionCallback {

    /** 도구 실행 직전. 정책 검사·허용 목록 검사보다 먼저 호출된다. */
    default void onStart(ToolCall call, String stepId) {
        // no-op
    }

    /** 도구 실행 종료 후. {@code detail}은 성공 시 출력, 실패·거절 시 오류 코드다. */
    default void onResult(ToolCall call, String stepId, boolean ok, String detail) {
        // no-op
    }

    /** 아무 동작도 하지 않는 콜백. */
    static ToolExecutionCallback noop() {
        return new ToolExecutionCallback() {};
    }
}
